"""Orquestrador do TrendBot usando a API local do Ollama."""
import json
import os
import re
import socket
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from typing import Dict, List

from . import blind_ranking
from .config import (BLIND_CONTEXT_WINDOW, BLIND_ESTIMATE_NOTICE, BLIND_MAX_GENERATION_TOKENS,
                     BLIND_PROMPT_TEMPLATE, BLIND_RANKING_CANDIDATES,
                     BLIND_RANKING_TIMEOUT, BLIND_REQUEST_TIMEOUT,
                     BLIND_TOPIC_EXAMPLES, DEFAULT_RETRIEVAL_K, DEFAULT_KEEP_ALIVE,
                     DEFAULT_MAX_GENERATION_TOKENS, DEFAULT_MODEL, DEFAULT_OLLAMA_URL,
                     DEFAULT_TEMPERATURE, INSUFFICIENT_EVIDENCE_MESSAGE, OLLAMA_THREADS,
                     PROMPT_TEMPLATE)

# Números de desempenho que a LLM não pode afirmar no modo cego.
PERFORMANCE_NUMBER = re.compile(
    r"\d[\d.,]*\s*(?:mil|milh\w*|bilh\w*|k|m|mi)?\s*(?:de\s+)?"
    r"(?:visualiza\w*|views?|plays?|curtid\w*|likes?|compartilhament\w*|comentarios?|salvament\w*)|"
    r"\d[\d.,]*\s*%\s*(?:de\s+)?(?:taxa\s+de\s+)?engaj\w*|engaj\w*\s+de\s+\d"
)


class TrendBot:
    def __init__(self, retriever, base_url: str = DEFAULT_OLLAMA_URL,
                 temperature: float = DEFAULT_TEMPERATURE, keep_alive: str = DEFAULT_KEEP_ALIVE,
                 metrics=None, mode: str = "completo", answer_log=None, model: str = None):
        self.retriever = retriever
        self.base_url = base_url.rstrip("/")
        self.temperature = temperature
        self.keep_alive = keep_alive
        self.model_name = model or DEFAULT_MODEL
        self.metrics = metrics
        self.base_k = getattr(retriever, "k", DEFAULT_RETRIEVAL_K)
        self.chat_history: List[str] = []
        self._diagnostics = {}
        if mode not in {"completo", "cego"}:
            raise ValueError("O modo deve ser 'completo' ou 'cego'.")
        self.mode = mode
        self.blind = mode == "cego"
        self.prompt_template = BLIND_PROMPT_TEMPLATE if self.blind else PROMPT_TEMPLATE
        self.max_tokens = BLIND_MAX_GENERATION_TOKENS if self.blind else DEFAULT_MAX_GENERATION_TOKENS
        self.answer_log = answer_log
        self._estimate = False
        # Continuidade da conversa no modo cego.
        self._last_question = ""
        self._last_cards: List[Dict] = []
        self._shown_ids: set = set()
        self._follow_up = ""
        # Prazo da pergunta atual: todas as chamadas ao Ollama dividem o mesmo tempo.
        self._deadline = None
        self.ranking_candidates = BLIND_RANKING_CANDIDATES
        self.ranking_rounds = 1
        self.request_timeout = BLIND_REQUEST_TIMEOUT if self.blind else 300
        # Dados do último ranking (candidatos, notas e escolhidos), para o teste cego.
        self.last_ranking = None
        # Recebe uma frase curta a cada etapa demorada, para a tela não parecer travada.
        self.on_progress = lambda message: None

    def _answer(self, question: str, history: str) -> str:
        if self.blind:
            return self._blind_answer(question, history)
        population_request = self._requires_population_comparison(question)
        pattern_request = self._is_pattern_request(question) or population_request
        if hasattr(self.retriever, "get_retriever"):
            target_k = max(self.base_k, DEFAULT_RETRIEVAL_K)
            self.retriever.get_retriever(k=target_k,
                                         hashtag_filter=getattr(self.retriever, "hashtag_filter", None))
        retrieval_started = time.perf_counter()
        documents = self.retriever.search(question)
        terms = self._subject_terms(question)
        if terms and hasattr(self.retriever, "find_examples"):
            if "humor" in terms:
                terms.extend(["comédia", "engraçad", "piada"])
            if not any(any(term in document.get("page_content", "").lower() for term in terms)
                       for document in documents):
                documents = self.retriever.find_examples(terms) or documents
        video_ids = self._video_ids(documents)
        self._diagnostics.update(search_seconds=round(time.perf_counter() - retrieval_started, 3),
                                 retrieved_chunks=len(documents), distinct_videos=len(video_ids))
        if not documents:
            self._diagnostics["fallback_reason"] = "no_documents"
            return INSUFFICIENT_EVIDENCE_MESSAGE
        if population_request:
            examples = self._pattern_examples(question, documents)
            if not examples:
                self._diagnostics["fallback_reason"] = "population_without_examples"
                return INSUFFICIENT_EVIDENCE_MESSAGE
            self._diagnostics["fallback_reason"] = "population_requires_count"
            answer, cited_ids = examples
            sources = ", ".join(f"Vídeo ID: {video_id}" for video_id in cited_ids)
            return ("A busca encontrou estes exemplos relacionados à pergunta, mas não calculou "
                    "a frequência desse padrão no corpus inteiro:\n\n"
                    f"{answer}\n\nFontes do corpus: {sources}.")

        context = "\n\n---\n\n".join(
            f"Vídeo ID: {document['metadata'].get('video_id', 'N/A')}\n{document['page_content']}"
            for document in documents
        ) or "Nenhum documento relevante encontrado na base."
        scoped_question = question
        if pattern_request:
            subject = ", ".join(self._subject_terms(question)) or "o assunto perguntado"
            scoped_question = (f"Descreva apenas características observáveis nos vídeos recuperados "
                               f"relacionadas a {subject}. Cite o ID de cada exemplo. "
                               "Não afirme que são um formato típico do corpus nem que "
                               "a viralidade foi comprovada.")
        prompt = self.prompt_template.format(chat_history=history, context=context, question=scoped_question)
        self._diagnostics["prompt_chars"] = len(prompt)
        answer = self._generate(prompt)
        cited_ids = re.findall(r"\[Vídeo ID:\s*([^\]]+)\]", answer)
        model_abstained = answer.startswith("Com base no corpus atual") or answer == INSUFFICIENT_EVIDENCE_MESSAGE
        if not model_abstained and not self._claims_have_sources(answer, set(video_ids)):
            repair_prompt = (prompt + "\n\nRascunho a corrigir:\n" + answer +
                             "\n\nReescreva a resposta somente com fatos presentes no contexto. "
                             "Cite [Vídeo ID: ...] em cada frase factual. Exclua afirmações sem fonte. "
                             "Se nenhuma afirmação puder ser sustentada, responda que faltam evidências.")
            answer = self._generate(repair_prompt)
            cited_ids = re.findall(r"\[Vídeo ID:\s*([^\]]+)\]", answer)
        if (model_abstained or not cited_ids or
                not self._claims_have_sources(answer, set(video_ids))):
            examples = self._pattern_examples(question, documents)
            if not examples:
                self._diagnostics["fallback_reason"] = "insufficient_evidence"
                return INSUFFICIENT_EVIDENCE_MESSAGE
            self._diagnostics["fallback_reason"] = ("model_abstained" if model_abstained
                                                     else "missing_or_invalid_citations")
            answer, cited_ids = examples
            sources = ", ".join(f"Vídeo ID: {video_id}" for video_id in cited_ids)
            caveat = ""
            if pattern_request:
                caveat = "Os exemplos recuperados não estabelecem um formato típico para todo o corpus. "
                if "viral" in question.lower():
                    caveat += "O projeto ainda não definiu um critério de viralidade. "
            return (caveat + "Não encontrei evidência suficiente para responder à pergunta inteira. "
                    "Estes registros do corpus tratam de termos relacionados:\n\n"
                    f"{answer}\n\nFontes do corpus: {sources}.")
        sources = ", ".join(f"Vídeo ID: {video_id}" for video_id in dict.fromkeys(cited_ids))
        if pattern_request:
            caveat = "Os exemplos recuperados não estabelecem um formato típico para todo o corpus."
            if "viral" in question.lower():
                caveat += " O projeto ainda não definiu um critério de viralidade."
            answer = f"{caveat} Nos exemplos recuperados:\n\n{answer}"
        return f"{answer}\n\nFontes do corpus: {sources}." if sources else answer

    # ----- Modo cego -------------------------------------------------------------------------

    def _history_text(self, answer: str) -> str:
        """No modo cego, os links (que trazem o @ do criador) não voltam para o prompt, e a
        resposta é encurtada para o histórico não pesar no contexto do llama3."""
        if not self.blind:
            return answer
        text = re.sub(r"\s*(?:Link: )?https?://\S+", "", answer)
        text = text.split("\n\nVídeos citados para conferir:")[0]
        return text if len(text) <= 500 else text[:500].rsplit(" ", 1)[0] + "…"

    def _retrieve(self, question: str) -> List[Dict]:
        if hasattr(self.retriever, "get_retriever"):
            self.retriever.get_retriever(k=max(self.base_k, DEFAULT_RETRIEVAL_K),
                                         hashtag_filter=getattr(self.retriever, "hashtag_filter", None))
        started = time.perf_counter()
        documents = self.retriever.search(question)
        terms = self._subject_terms(question)
        if terms and hasattr(self.retriever, "find_examples"):
            if not any(any(term in document.get("page_content", "").lower() for term in terms)
                       for document in documents):
                documents = self.retriever.find_examples(terms) or documents
        self._diagnostics.update(search_seconds=round(time.perf_counter() - started, 3),
                                 retrieved_chunks=len(documents),
                                 distinct_videos=len(self._video_ids(documents)))
        return documents

    def _blind_context(self, documents: List[Dict]) -> str:
        """Monta o contexto com cartões de conteúdo quando o corpus cego está disponível."""
        video_ids = self._video_ids(documents)
        rows = (self.metrics.content_rows(video_ids)
                if self.metrics is not None and hasattr(self.metrics, "content_rows") else {})
        blocks = []
        for document in documents:
            if len(blocks) >= BLIND_TOPIC_EXAMPLES:
                break
            video_id = str(document.get("metadata", {}).get("video_id", "N/A"))
            if video_id in rows:
                blocks.append(self.metrics.format_card(self.metrics.content_card(rows.pop(video_id))))
            elif not any(block.startswith(f"Vídeo ID: {video_id}\n") for block in blocks):
                blocks.append(f"Vídeo ID: {video_id}\n{document.get('page_content', '')}")
        return "\n\n---\n\n".join(blocks)

    @staticmethod
    def _normalize_citations(answer: str) -> str:
        """Converte (Vídeo ID 1), [Vídeo ID: 1, 2] e variações para [Vídeo ID: 1] [Vídeo ID: 2]."""
        def canonical(match):
            ids = re.findall(r"\d+", match.group(0))
            return " ".join(f"[Vídeo ID: {video_id}]" for video_id in ids) if ids else match.group(0)
        return re.sub(r"[\[(]\s*(?:\*\*)?V[íi]deos?\s*(?:ID|IDs)?\s*:?\s*[\d\s,;eE]+(?:\*\*)?\s*[\])]",
                      canonical, answer)

    MISSING_CITATIONS = "cite as fontes no formato [Vídeo ID: ...], com IDs do contexto"

    @staticmethod
    def _blind_problems(answer: str, valid_ids: set) -> List[str]:
        problems = []
        cited = set(re.findall(r"\[Vídeo ID:\s*([^\]]+)\]", answer))
        if not cited & valid_ids:
            problems.append(TrendBot.MISSING_CITATIONS)
        normalized = TrendBot._plain(answer)
        if PERFORMANCE_NUMBER.search(normalized):
            problems.append("retire os números de visualizações, curtidas, comentários ou engajamento, "
                            "que você não conhece")
        for match in re.finditer(r"\b(viralizou|viralizaram|foi um sucesso|fez sucesso|bombou)\b", normalized):
            # Frases negativas ou hipotéticas ("não dá para saber se viralizou") são permitidas.
            before = normalized[max(0, match.start() - 60):match.start()]
            if not re.search(r"\b(nao|nem|se|sem|saber|provavel\w*|talvez|pode\w*|poderia\w*|"
                             r"estim\w*|hipotes\w*|por que|porque|pergunta|indica\w*)\b", before):
                problems.append("não afirme que um vídeo viralizou ou fez sucesso; apresente como estimativa")
                break
        return problems

    @staticmethod
    def _drop_unknown_citations(answer: str, valid_ids: set) -> str:
        """Tira citações de IDs que não estão no contexto, sem descartar a resposta."""
        return re.sub(r"\s*\[Vídeo ID:\s*([^\]]+)\]",
                      lambda match: match.group(0) if match.group(1).strip() in valid_ids else "", answer)

    @staticmethod
    def _plain(text: str) -> str:
        decomposed = unicodedata.normalize("NFKD", text.lower())
        return "".join(char for char in decomposed if not unicodedata.combining(char))

    PROMPT_ECHO = re.compile(r"\n\s*(?:Contexto|Pedido|Conversa anterior|Histórico recente|"
                             r"Contagem no corpus|Vídeo ID):", re.IGNORECASE)

    def _clean_answer(self, answer: str) -> str:
        """Modelos pequenos às vezes continuam escrevendo o próprio prompt; corta ali."""
        match = self.PROMPT_ECHO.search("\n" + answer)
        return answer[:max(0, match.start() - 1)].strip() if match else answer.strip()

    def _blind_generate(self, context: str, history: str, request: str, valid_ids: set):
        if not self._follow_up:
            # Pergunta nova: o histórico só confunde modelos pequenos (respondiam à anterior).
            history = "Nenhuma."
        prompt = self.prompt_template.format(chat_history=history, context=context, question=request)
        self._diagnostics["prompt_chars"] = len(prompt)
        try:
            answer = self._drop_unknown_citations(
                self._normalize_citations(self._clean_answer(self._generate(prompt))), valid_ids)
        except (TimeoutError, socket.timeout):
            return "", [self._timeout_problem()]
        problems = self._blind_problems(answer, valid_ids)
        if problems == [self.MISSING_CITATIONS] and answer and not answer.startswith("O TrendBot analisa"):
            # Modelos pequenos esquecem o formato da citação. A análise foi feita sobre os
            # vídeos do contexto, então eles entram como fonte em vez de gastar outra chamada.
            self._diagnostics["citacoes_anexadas"] = True
            ordered = [video_id for video_id in re.findall(r"Vídeo ID: (\S+)", context) if video_id in valid_ids]
            sources = " ".join(f"[Vídeo ID: {video_id}]" for video_id in dict.fromkeys(ordered))
            return f"{answer}\n\nVídeos analisados: {sources}", []
        if problems:
            self._diagnostics["rascunho_rejeitado"] = answer[:1500]
            self._diagnostics["problemas_rascunho"] = problems
        if (problems and not answer.startswith("O TrendBot analisa exclusivamente")
                and self._time_left() >= 20):
            try:
                answer = self._normalize_citations(self._clean_answer(self._generate(prompt + "\n\nRascunho a corrigir:\n" + answer +
                                        "\n\nReescreva a resposta e corrija: " + "; ".join(problems) + ".")))
            except (TimeoutError, socket.timeout):
                return "", [self._timeout_problem()]
            answer = self._drop_unknown_citations(answer, valid_ids)
            problems = self._blind_problems(answer, valid_ids)
        return answer, problems

    TIMEOUT_PROBLEM = "tempo esgotado"

    def _timeout_problem(self) -> str:
        return f"{self.TIMEOUT_PROBLEM}: o {self.model_name} não respondeu em {self.request_timeout} s"

    def _blind_failure(self, problems: List[str]) -> str:
        if any(problem.startswith(self.TIMEOUT_PROBLEM) for problem in problems):
            return (f"O {self.model_name} não terminou a análise em {self.request_timeout} s, "
                    "então a resposta abaixo vem direto do corpus. ")
        return "Não consegui gerar uma análise que respeitasse as regras do modo cego. "

    def _corpus_only(self, problems: List[str], query: str, cards: List[Dict], header: str) -> str:
        """Resposta sem LLM: contagens do corpus (hashtags, músicas, grupos, criadores) e
        exemplos com o resumo de cada vídeo."""
        parts = [self._blind_failure(problems).strip(), header]
        profile = (self.metrics.scope_profile(query)
                   if query and hasattr(self.metrics, "scope_profile") else None)
        if profile:
            parts.append(profile)
        lines = []
        for card in cards:
            text = card.get("resumo") or card.get("legenda") or card.get("descricao") or ""
            text = re.split(r"(?<=[.!?])\s+", " ".join(text.split()), maxsplit=1)[0][:260]
            lines.append(f"- [Vídeo ID: {card['id']}] {text}")
        if lines:
            parts.append("Exemplos:\n" + "\n".join(lines))
        return "\n\n".join(part for part in parts if part)

    def _blind_request(self, question: str) -> str:
        if self._estimate:
            return (f"{question}\n\nA pergunta pede um dado de desempenho que você não tem. "
                    "Responda com uma estimativa baseada só no conteúdo dos vídeos do contexto: "
                    "indique quais vídeos ou tipos de vídeo provavelmente se destacam, explique os "
                    "elementos do conteúdo que sustentam a estimativa e dê o grau de confiança. "
                    "Não escreva números de desempenho.")
        return question

    FOLLOW_TOPIC = re.compile(r"^\s*e\s+(?:sobre|com|de|do|da|dos|das|no|na|nos|nas|em|"
                              r"quanto a|em relacao a|os de|as de|o de|a de)\s+(.+?)\s*[?!.]*$")
    FOLLOW_MORE = re.compile(r"\b(?:mais|outros|outras|novos)\s+(?:exemplos?|videos?)\b|"
                             r"^\s*(?:me\s+)?(?:mostra|manda|da|tem)\s+mais\b|^\s*mais\s*[?!.]*$")
    FOLLOW_REFER = re.compile(r"\b(?:nesses|nessas|desses|dessas|esses|essas|deles|delas|neles|nelas|"
                              r"isso|disso|nisso|eles|elas|esse|essa|desse|dessa|nesse|nessa)\b")

    def _resolve_follow_up(self, question: str) -> str:
        """Transforma "e sobre futebol?" ou "mais exemplos" numa pergunta completa,
        usando a pergunta anterior. Devolve a pergunta como está se não for continuação."""
        self._follow_up = ""
        if not self.blind or not self._last_question or not hasattr(self.metrics, "lexical_index"):
            return question
        plain = self._plain(question)
        topic = self.FOLLOW_TOPIC.match(plain)
        if topic:
            new_topic = (question[topic.start(1):topic.end(1)] if len(question) == len(plain)
                         else topic.group(1))
            previous = self.metrics.lexical_index.search(self._last_question)
            if previous:
                anchor = previous["anchor"]
                words = re.findall(r"\w+", self._last_question)
                target = next((word for word in words if self._plain(word) == anchor), None)
                if target:
                    self._follow_up = "novo_tema"
                    return re.sub(rf"\b{re.escape(target)}\b", new_topic, self._last_question, count=1)
            self._follow_up = "novo_tema"
            return f"{self._last_question} ({new_topic})"
        if self.FOLLOW_MORE.search(plain):
            self._follow_up = "mais_exemplos"
            return self._last_question
        if self._last_cards and self.FOLLOW_REFER.search(plain) and len(plain.split()) <= 14:
            self._follow_up = "mesmos_videos"
        return question

    def _scoped_answer(self, question: str, history: str):
        """Análise dos vídeos escolhidos pelos termos mais específicos da pergunta.

        Um termo raro no corpus ("libertadores", "#capcutpioneer", o nome de uma música)
        define o recorte; os demais termos ordenam os vídeos. Comparações recebem exemplos
        dos dois lados. Sem termo encontrado no corpus, devolve None e a busca semântica entra."""
        if not hasattr(self.metrics, "lexical_scope"):
            return None
        if self._follow_up == "mesmos_videos":
            scope = {"cards": self._last_cards, "summary": "Contagem no corpus: a pergunta se refere aos "
                     f"{len(self._last_cards)} vídeos da resposta anterior."}
        else:
            exclude = self._shown_ids if self._follow_up == "mais_exemplos" else ()
            scope = self.metrics.lexical_scope(question, limit=BLIND_TOPIC_EXAMPLES, exclude=exclude)
        if not scope or not scope["cards"]:
            return None
        cards = scope["cards"]
        self._last_cards = cards
        self._shown_ids.update(card["id"] for card in cards)
        self._diagnostics.update(route="blind_scope", scope=scope["summary"],
                                 matched_videos=scope.get("anchor_count"))
        blocks = []
        for card in cards:
            block = self.metrics.format_card(card)
            if card.get("lado"):
                block = f"Grupo comparado: {card['lado']}\n{block}"
            blocks.append(block)
        context = (scope["summary"] + f" Os exemplos abaixo foram {self.metrics.SCOPE_SELECTION}."
                   "\n\n---\n\n" + "\n\n---\n\n".join(blocks))
        request = self._blind_request(question)
        if scope.get("comparison"):
            request += ("\nCompare os dois grupos: o que muda em tema, formato, tom, gancho e produção, "
                        "com exemplos de cada lado.")
        answer, problems = self._blind_generate(context, history, request,
                                                {card["id"] for card in cards})
        base = (scope["summary"].replace("Contagem no corpus: ", "(Base: ").rstrip(".") +
                f"; análise de {len(cards)} exemplos, {self.metrics.SCOPE_SELECTION}.)")
        if answer.startswith("O TrendBot analisa exclusivamente"):
            return answer
        if problems:
            self._diagnostics["fallback_reason"] = "blind_rules: " + "; ".join(problems)
            query = "" if self._follow_up == "mesmos_videos" or scope.get("comparison") else question
            header = scope["summary"].replace("Contagem no corpus: ", "No corpus: ")
            return self._corpus_only(problems, query, cards, header)
        return f"{answer}\n\n{base}"

    def _pick_cards(self, cards: List[str], metric: str, places: int) -> List[int]:
        """Posições dos vídeos que a LLM escolheu no grupo, da melhor para a pior."""
        prompt = blind_ranking.pick_prompt(cards, metric, places)
        picks = []
        for _attempt in range(2):
            answer = self._generate(prompt, schema=blind_ranking.pick_schema(len(cards), places),
                                    max_tokens=12 * places + 12, temperature=0)
            picks = blind_ranking.parse_picks(answer, len(cards), places)
            if picks:
                break
        return picks

    def _ranking_answer(self, request: Dict) -> str:
        """Lista ordenada dos vídeos que a LLM estima terem mais visualizações no tema."""
        theme = self.metrics.theme_rows(request["topic"])
        value = self.metrics._value
        theme_ids = [value(row, "IDPostagemFonte") for row in theme["rows"]]
        self._diagnostics.update(route="blind_ranking", matched_videos=len(theme_ids))
        if not theme_ids:
            self._diagnostics["fallback_reason"] = "ranking_without_videos"
            return INSUFFICIENT_EVIDENCE_MESSAGE
        # Os mais ligados ao tema entram na leitura, em ordem de sorteio.
        rows = {value(row, "IDPostagemFonte"): row for row in theme["rows"][:self.ranking_candidates]}
        groups = -(-len(rows) // blind_ranking.BATCH_SIZE)
        places = blind_ranking.places_for(request["top"], groups)
        scores, first_places, timed_out = {}, [], False
        self._deadline = time.monotonic() + max(self.request_timeout, BLIND_RANKING_TIMEOUT)
        # Cada rodada sorteia grupos novos, para a posição no grupo não decidir a lista.
        for round_number in range(self.ranking_rounds):
            order = sorted(rows, key=lambda video_id: blind_ranking.draw_key(video_id, f"rodada{round_number}"))
            # Grupos de tamanho parecido: um grupo com um só vídeo ganharia sem disputa.
            for number, batch in enumerate([order[start::groups] for start in range(groups)], 1):
                self.on_progress(f"Lendo os vídeos: grupo {round_number * groups + number} de "
                                 f"{self.ranking_rounds * groups}")
                try:
                    picks = self._pick_cards([blind_ranking.card_text(rows[video_id], value)
                                              for video_id in batch], request["metric"],
                                             min(places, len(batch)))
                except (TimeoutError, socket.timeout):
                    timed_out = True
                    break
                if not picks:
                    continue
                first_places.append(picks[0] + 1)
                for video_id in batch:
                    scores.setdefault(video_id, 0)
                for place, index in enumerate(picks):
                    scores[batch[index]] += places - place
            if timed_out:
                break
        unread = [video_id for video_id in rows if video_id not in scores]
        ranked = sorted(scores, key=lambda video_id: (-scores[video_id],
                                                      blind_ranking.draw_key(video_id, "desempate")))
        chosen = ranked[:request["top"]]
        self.last_ranking = {"tema": theme["label"], "metrica": request["metric"], "top": request["top"],
                             "ids_tema": theme_ids, "ids_lidos": list(rows), "notas": scores,
                             "ids_sem_resposta": unread, "primeiros_lugares": first_places,
                             "escolhidos": chosen}
        if not chosen:
            self._diagnostics["fallback_reason"] = "ranking_without_scores"
            return self._blind_failure([self._timeout_problem()] if timed_out else []).strip()
        about = f" sobre '{theme['label']}'" if theme["label"] else ""
        intro = (f"Este é o vídeo{about} que eu estimo ter mais {request['metric']}:" if len(chosen) == 1 else
                 f"Estes são os {len(chosen)} vídeos{about} que eu estimo terem mais {request['metric']}, "
                 "do maior para o menor:")
        lines = []
        for position, video_id in enumerate(chosen, 1):
            text = value(rows[video_id], "resumo") or value(rows[video_id], "postagem")
            text = re.split(r"(?<=[.!?])\s+", " ".join(text.split()), maxsplit=1)[0][:200]
            lines.append(f"{position}. [Vídeo ID: {video_id}] {text}")
        read = len(scores)
        return (intro + "\n\n" + "\n".join(lines) +
                f"\n\n(Base: o corpus tem {len(theme_ids)} vídeos{about}; o modelo leu {read} deles, "
                "os mais ligados ao tema.)")

    def blind_duel(self, first_row, second_row, metric: str = "visualizações"):
        """Qual dos dois vídeos a LLM estima ter mais visualizações: "A", "B" ou None."""
        self._deadline = None
        value = self.metrics._value
        prompt = blind_ranking.duel_prompt(blind_ranking.card_text(first_row, value),
                                           blind_ranking.card_text(second_row, value), metric)
        return blind_ranking.parse_duel(self._generate(prompt, schema=blind_ranking.DUEL_SCHEMA,
                                                       max_tokens=16, temperature=0))

    def _blind_answer(self, question: str, history: str) -> str:
        ranking = (blind_ranking.parse_request(question)
                   if self._estimate and hasattr(self.metrics, "theme_rows") else None)
        if ranking is not None:
            return self._ranking_answer(ranking)
        scoped = self._scoped_answer(question, history)
        if scoped is not None:
            return scoped
        documents = self._retrieve(question)
        if not documents:
            self._diagnostics["fallback_reason"] = "no_documents"
            return INSUFFICIENT_EVIDENCE_MESSAGE
        video_ids = set(self._video_ids(documents))
        answer, problems = self._blind_generate(self._blind_context(documents), history,
                                                self._blind_request(question), video_ids)
        if answer.startswith("O TrendBot analisa exclusivamente"):
            return answer
        if problems:
            self._diagnostics["fallback_reason"] = "blind_rules: " + "; ".join(problems)
            examples = self._pattern_examples(question, documents)
            if not examples:
                return INSUFFICIENT_EVIDENCE_MESSAGE
            text, cited_ids = examples
            sources = ", ".join(f"Vídeo ID: {video_id}" for video_id in cited_ids)
            return (self._blind_failure(problems) +
                    "Estes registros do corpus tratam de termos relacionados:\n\n"
                    f"{text}\n\nFontes do corpus: {sources}.")
        return answer

    def _analyze_topic(self, report: Dict, history: str) -> str:
        """Rota híbrida: a contagem vem do corpus cego e a análise dos exemplos vem da LLM."""
        cards = []
        if hasattr(self.metrics, "topic_examples"):
            cards = self.metrics.topic_examples(report["topic"], limit=BLIND_TOPIC_EXAMPLES)
        if not cards:
            return self._present_topic_report(report)
        label = report.get("label", report["topic"])
        context = (f"Contagem no corpus: {report['count']} vídeos mencionam '{label}' "
                   f"nos textos do corpus selecionado. Os exemplos abaixo foram "
                   f"{self.metrics.EXAMPLE_SELECTION}.\n\n---\n\n" +
                   "\n\n---\n\n".join(self.metrics.format_card(card) for card in cards))
        request = (f"Analise o que os vídeos sobre '{label}' mostram: temas, formatos, "
                   "ganchos, pessoas e padrões de produção, e o que isso sugere para quem quer criar "
                   "conteúdo sobre o tema.")
        answer, problems = self._blind_generate(context, history, request,
                                                {card["id"] for card in cards})
        if problems:
            self._diagnostics["fallback_reason"] = "blind_rules: " + "; ".join(problems)
            return self._corpus_only(problems, report["topic"], cards,
                                     f"Encontrei {report['count']} vídeos que mencionam '{label}' "
                                     "nos textos do corpus selecionado.")
        if answer.startswith("O TrendBot analisa exclusivamente"):
            return self._present_topic_report(report)
        self._diagnostics["route"] = "topic_analysis"
        return (f"Encontrei {report['count']} vídeos que mencionam '{label}' nos textos "
                f"do corpus selecionado. A análise abaixo usa {len(cards)} exemplos "
                f"{self.metrics.EXAMPLE_SELECTION}.\n\n{answer}")

    def warm_up(self) -> float:
        """Carrega o modelo na memória antes da primeira pergunta. Devolve os segundos
        gastos, ou -1 se o Ollama não respondeu."""
        started = time.perf_counter()
        payload = json.dumps({"model": self.model_name, "prompt": "Oi", "stream": False,
                              "keep_alive": self.keep_alive,
                              "options": {"num_predict": 1, "num_thread": OLLAMA_THREADS,
                                          "num_ctx": 2048}}).encode("utf-8")
        request = urllib.request.Request(f"{self.base_url}/api/generate", data=payload,
                                         headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                response.read()
        except Exception:
            return -1
        return time.perf_counter() - started

    def _time_left(self) -> float:
        if self._deadline is None:
            return float(self.request_timeout)
        return self._deadline - time.monotonic()

    def _context_size(self, prompt: str, max_tokens: int = None) -> int:
        """Menor janela (múltiplo de 1024) que cabe o prompt e a resposta: janela maior
        só gasta memória e tempo na CPU."""
        needed = len(prompt) // 3 + (max_tokens or self.max_tokens) + 256
        return max(2048, min(BLIND_CONTEXT_WINDOW, -(-needed // 1024) * 1024))

    def _generate(self, prompt: str, schema: Dict = None, max_tokens: int = None,
                  temperature: float = None) -> str:
        """Chama o Ollama em streaming e para no prazo da pergunta. Fechar a conexão
        cancela a geração no Ollama, então a CPU é liberada na hora."""
        started = time.perf_counter()
        if self._deadline is None:
            # O prazo começa na primeira chamada ao modelo da pergunta e vale para as seguintes.
            self._deadline = time.monotonic() + self.request_timeout
        left = self._time_left()
        if left < 5:
            raise TimeoutError("sem tempo para chamar o modelo")
        deadline = time.monotonic() + left
        request_data = {"model": self.model_name, "prompt": prompt, "stream": True,
                        "keep_alive": self.keep_alive,
                        "options": {"temperature": self.temperature if temperature is None else temperature,
                                    "num_predict": max_tokens or self.max_tokens,
                                    "num_thread": OLLAMA_THREADS}}
        if self.blind:
            request_data["options"]["num_ctx"] = self._context_size(prompt, max_tokens)
        if schema:
            # Saída estruturada do Ollama: a resposta segue o esquema JSON.
            request_data["format"] = schema
        payload = json.dumps(request_data).encode("utf-8")
        request = urllib.request.Request(f"{self.base_url}/api/generate", data=payload,
                                         headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=left) as response:
                if not hasattr(response, "readline"):
                    raw = response.read().decode("utf-8")
                    return "".join(json.loads(line).get("response", "")
                                   for line in raw.splitlines() if line.strip()).strip()
                pieces = []
                while True:
                    if time.monotonic() > deadline:
                        raise TimeoutError("prazo da pergunta esgotado")
                    line = response.readline()
                    if not line:
                        break
                    if not line.strip():
                        continue
                    chunk = json.loads(line.decode("utf-8"))
                    if chunk.get("error"):
                        raise RuntimeError(f"Ollama: {chunk['error']}")
                    pieces.append(chunk.get("response", ""))
                    if chunk.get("done"):
                        # Tempos medidos pelo próprio Ollama, em segundos, para o log da sessão.
                        self._diagnostics.setdefault("ollama_tempos", []).append({
                            "carregar_modelo": round(chunk.get("load_duration", 0) / 1e9, 1),
                            "ler_prompt": round(chunk.get("prompt_eval_duration", 0) / 1e9, 1),
                            "tokens_prompt": chunk.get("prompt_eval_count"),
                            "gerar": round(chunk.get("eval_duration", 0) / 1e9, 1),
                            "tokens_gerados": chunk.get("eval_count")})
                        break
                return "".join(pieces).strip()
        finally:
            self._diagnostics["ollama_calls"] = self._diagnostics.get("ollama_calls", 0) + 1
            self._diagnostics["ollama_seconds"] = round(
                self._diagnostics.get("ollama_seconds", 0) + time.perf_counter() - started, 3)

    @staticmethod
    def _video_link(video):
        url = video.get("url", "")
        parsed = urllib.parse.urlparse(url)
        if (parsed.scheme == "https" and parsed.hostname and
                (parsed.hostname == "tiktok.com" or parsed.hostname.endswith(".tiktok.com")) and
                str(video.get("id", "")) in parsed.path):
            return url
        return ""

    def _with_video_links(self, answer: str, explain: bool = False) -> str:
        if self.metrics is None or not hasattr(self.metrics, "video_details"):
            return answer
        cited_ids = list(dict.fromkeys(re.findall(r"\[Vídeo ID:\s*([^\]]+)\]", answer)))
        if not cited_ids:
            return answer
        details = self.metrics.video_details(cited_ids)
        links = []
        described = 0
        for video_id in cited_ids:
            video = details.get(video_id, {})
            link = self._video_link(video)
            summary = video.get("summary", "")
            protected = re.sub(r"\b(Jr|Sr|Sra|Dr|Dra)\.", r"\1<dot>", summary)
            first_sentence = (re.split(r"(?<=[.!?])\s+", protected, maxsplit=1)[0].replace("<dot>", ".")
                              if summary else "")
            description = (first_sentence if explain and described < 5 and first_sentence
                           and first_sentence not in answer else "")
            if description:
                described += 1
            new_link = link if link and link not in answer else ""
            if description or new_link:
                card = f"- [Vídeo ID: {video_id}]"
                if description:
                    card += f" {description}"
                if new_link:
                    card += f" Link: {new_link}"
                links.append(card)
        return answer + ("\n\nVídeos citados para conferir:\n" + "\n".join(links) if links else "")

    def _present_topic_report(self, report: Dict) -> str:
        videos = report["videos"]
        lines = []
        for number, video in enumerate(videos, 1):
            explanation = video["summary"] or "O corpus não descreve este vídeo com detalhes suficientes."
            card = f"{number}. [Vídeo ID: {video['id']}] {explanation}"
            link = self._video_link(video)
            card += f"\n   Link: {link}" if link else "\n   Link não disponível no CSV."
            lines.append(card)
        return (f"Encontrei {report['count']} vídeos que mencionam "
                f"'{report.get('label', report['topic'])}' "
                f"nos textos do corpus selecionado. Entre os {len(videos)} "
                f"{report.get('selection', 'mais vistos')}:\n\n" +
                "\n\n".join(lines) +
                "\n\nEsses exemplos mostram postagens sobre o tema; a base não contém "
                "as opiniões dos comentários.")

    @staticmethod
    def _video_ids(documents: List[Dict]) -> List[str]:
        return list(dict.fromkeys(
            str(document.get("metadata", {}).get("video_id"))
            for document in documents
            if document.get("metadata", {}).get("video_id") is not None
        ))

    @staticmethod
    def _claims_have_sources(answer: str, valid_ids: set) -> bool:
        """Exige uma fonte recuperada para cada afirmação factual da resposta."""
        for line in answer.splitlines():
            line = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip()
            if not line or line.endswith(":"):
                continue
            for claim in re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ])", line):
                if not claim.strip():
                    continue
                citations = re.findall(r"\[Vídeo ID:\s*([^\]]+)\]", claim)
                if not citations or any(video_id not in valid_ids for video_id in citations):
                    return False
        return True

    @staticmethod
    def _requires_population_comparison(question: str) -> bool:
        normalized = re.sub(r"[^\w\s]", "", question.lower())
        markers = ("mais frequente", "frequente", "predomina", "mais popular",
                   "mais usado", "mais eficaz", "funciona melhor", "gera mais",
                   "geram mais", "em geral", "de forma geral", "na maioria",
                   "costuma", "costumam", "normalmente", "geralmente",
                   "qual tipo", "quais tipos")
        return any(marker in normalized for marker in markers)

    @staticmethod
    def _is_pattern_request(question: str) -> bool:
        normalized = re.sub(r"[^\w\s]", "", question.lower())
        return any(marker in normalized for marker in ("típico", "tipico", "padrão", "padrao", "comum"))

    @staticmethod
    def _subject_terms(question: str) -> List[str]:
        ignored = {"qual", "quais", "quem", "como", "costuma", "costumam", "normalmente",
                   "geralmente", "frequente", "aparecer", "aparecem", "aparece",
                   "criadores", "brasileiros", "brasileiras", "reagem", "reage", "notícias", "noticias",
                   "formato", "tipico", "típico", "padrao", "padrão",
                   "comum", "video", "vídeo", "videos", "vídeos", "viral", "virais",
                   "sobre", "entre", "corpus", "conteudo", "conteúdo"}
        return list(dict.fromkeys(
            word for word in re.findall(r"\b\w{5,}\b", question.lower()) if word not in ignored
        ))

    def _pattern_examples(self, question: str, documents: List[Dict]):
        terms = self._subject_terms(question)
        if not terms:
            return None
        if "humor" in terms:
            terms.extend(["comédia", "engraçad", "piada"])
        source_ids = self._video_ids(documents)
        summaries = (self.metrics.example_summaries(source_ids)
                     if self.metrics is not None and hasattr(self.metrics, "example_summaries") else {})
        examples = []
        cited_ids = []
        for document in documents:
            raw_id = document.get("metadata", {}).get("video_id")
            video_id = str(raw_id) if raw_id is not None else ""
            content = " ".join(document.get("page_content", "").split())
            lowered = content.lower()
            positions = [lowered.find(term) for term in terms if term in lowered]
            summary = summaries.get(video_id, "")
            if not video_id or video_id in cited_ids or (not positions and not any(term in summary.lower() for term in terms)):
                continue
            if summary:
                examples.append(f"- [Vídeo ID: {video_id}] No resumo do CSV: {summary}")
                cited_ids.append(video_id)
                if len(examples) == 3:
                    break
                continue
            summary_start = lowered.find("resumo:")
            start = summary_start if summary_start >= 0 else max(0, min(positions) - 40)
            excerpt = content[start:start + 260].strip()
            if start and summary_start < 0:
                excerpt = "…" + excerpt
            if start + 260 < len(content):
                excerpt += "…"
            examples.append(f"- [Vídeo ID: {video_id}] {excerpt}")
            cited_ids.append(video_id)
            if len(examples) == 3:
                break
        return ("\n".join(examples), cited_ids) if examples else None

    def ask(self, question: str) -> str:
        started = time.perf_counter()
        self._deadline = None
        self._diagnostics = {"route": "rag"}
        self.last_ranking = None
        self._estimate = False
        answer = None
        original_question = question
        try:
            normalized = re.sub(r"[^\w\s]", "", question.lower()).strip()
            if normalized in {"oi", "ola", "olá", "bom dia", "boa tarde", "boa noite", "quem e voce", "quem é você"}:
                self._diagnostics["route"] = "greeting"
                answer = ("Oi! Eu analiso 5.000 vídeos do TikTok brasileiro para ajudar quem cria conteúdo: "
                          "do que estão falando, como os vídeos de um tema são feitos, que músicas e hashtags "
                          "aparecem juntas e quem publica sobre cada assunto. Você pode perguntar, por exemplo:\n"
                          "- Que tipo de humor aparece nos vídeos sobre comida?\n"
                          "- O que os criadores estão fazendo com a música Six Seven?\n"
                          "- Qual a diferença entre os vídeos de funk e sertanejo?\n"
                          "Depois dá para continuar com \"e sobre futebol?\" ou \"mais exemplos\".")
                return answer
            question = self._resolve_follow_up(question)
            if question != original_question or self._follow_up:
                self._diagnostics.update(follow_up=self._follow_up, resolved_question=question)
            history = "\n".join(self.chat_history[-4:]) or "Nenhuma conversa anterior."
            if self.metrics is not None:
                metric_answer = self.metrics.answer(question)
                self._estimate = self.blind and bool(getattr(self.metrics, "last_estimate_request", False))
                if metric_answer is not None:
                    self._diagnostics["route"] = "corpus_metrics"
                    matched = getattr(self.metrics, "last_match_count", None)
                    if matched is not None:
                        self._diagnostics["matched_videos"] = matched
                    topic_report = getattr(self.metrics, "last_topic_report", None)
                    if topic_report and topic_report["videos"]:
                        self._diagnostics["route"] = "topic_explanations"
                        metric_answer = (self._analyze_topic(topic_report, history) if self.blind
                                         else self._present_topic_report(topic_report))
                        if self.blind:
                            metric_answer = self._with_video_links(metric_answer)
                    else:
                        metric_answer = self._with_video_links(metric_answer, explain=True)
                    self.chat_history.extend([f"Usuário: {original_question}",
                                              f"TrendBot: {self._history_text(metric_answer)}"])
                    self._last_question = question
                    answer = metric_answer
                    return answer
            if self._estimate:
                self._diagnostics["route"] = "blind_estimate"
            answer = self._answer(question, history)
            if self._estimate and answer != INSUFFICIENT_EVIDENCE_MESSAGE:
                answer = f"{BLIND_ESTIMATE_NOTICE}\n\n{answer}"
            answer = self._with_video_links(answer)
            self.chat_history.extend([f"Usuário: {original_question}",
                                      f"TrendBot ({self.model_name}): {self._history_text(answer)}"])
            self._last_question = question
            return answer
        finally:
            if self.answer_log is not None and answer is not None:
                self.answer_log.record(question=original_question, answer=answer,
                                       route=self._diagnostics.get("route", ""),
                                       estimate=self._estimate, mode=self.mode,
                                       details=self._diagnostics, ranking=self.last_ranking)
            if os.getenv("TRENDBOT_DIAGNOSTICO") == "1":
                self._diagnostics["total_seconds"] = round(time.perf_counter() - started, 3)
                print("[Diagnóstico] " + json.dumps(self._diagnostics, ensure_ascii=False), file=sys.stderr)
