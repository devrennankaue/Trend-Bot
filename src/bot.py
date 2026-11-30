"""Orquestrador do TrendBot usando a API local do Ollama."""
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from typing import Dict, List

from .config import (BLIND_CONTEXT_WINDOW, BLIND_ESTIMATE_NOTICE, BLIND_MAX_GENERATION_TOKENS,
                     BLIND_PROMPT_TEMPLATE, BLIND_TOPIC_EXAMPLES, DEFAULT_RETRIEVAL_K, DEFAULT_KEEP_ALIVE,
                     DEFAULT_MAX_GENERATION_TOKENS, DEFAULT_MODEL, DEFAULT_OLLAMA_URL,
                     DEFAULT_TEMPERATURE, INSUFFICIENT_EVIDENCE_MESSAGE, PROMPT_TEMPLATE)

# Números de desempenho que a LLM não pode afirmar no modo cego.
PERFORMANCE_NUMBER = re.compile(
    r"\d[\d.,]*\s*(?:mil|milh\w*|bilh\w*|k|m|mi)?\s*(?:de\s+)?"
    r"(?:visualiza\w*|views?|plays?|curtid\w*|likes?|compartilhament\w*|comentarios?|salvament\w*)|"
    r"\d[\d.,]*\s*%\s*(?:de\s+)?(?:taxa\s+de\s+)?engaj\w*|engaj\w*\s+de\s+\d"
)


class TrendBot:
    def __init__(self, retriever, base_url: str = DEFAULT_OLLAMA_URL,
                 temperature: float = DEFAULT_TEMPERATURE, keep_alive: str = DEFAULT_KEEP_ALIVE,
                 metrics=None, mode: str = "completo", answer_log=None):
        self.retriever = retriever
        self.base_url = base_url.rstrip("/")
        self.temperature = temperature
        self.keep_alive = keep_alive
        self.model_name = DEFAULT_MODEL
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
        """No modo cego, os links (que trazem o @ do criador) não voltam para o prompt."""
        return re.sub(r"\s*(?:Link: )?https?://\S+", "", answer) if self.blind else answer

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
    def _blind_problems(answer: str, valid_ids: set) -> List[str]:
        problems = []
        cited = set(re.findall(r"\[Vídeo ID:\s*([^\]]+)\]", answer))
        if not cited:
            problems.append("cite as fontes no formato [Vídeo ID: ...]")
        if cited - valid_ids:
            problems.append("use apenas IDs presentes no contexto: " + ", ".join(sorted(cited - valid_ids)))
        normalized = TrendBot._plain(answer)
        if PERFORMANCE_NUMBER.search(normalized):
            problems.append("retire os números de visualizações, curtidas, comentários ou engajamento, "
                            "que você não conhece")
        if re.search(r"\b(viralizou|viralizaram|foi um sucesso|fez sucesso)\b", normalized):
            problems.append("não afirme que um vídeo viralizou ou fez sucesso; apresente como estimativa")
        return problems

    @staticmethod
    def _plain(text: str) -> str:
        decomposed = unicodedata.normalize("NFKD", text.lower())
        return "".join(char for char in decomposed if not unicodedata.combining(char))

    def _blind_generate(self, context: str, history: str, request: str, valid_ids: set):
        prompt = self.prompt_template.format(chat_history=history, context=context, question=request)
        self._diagnostics["prompt_chars"] = len(prompt)
        answer = self._generate(prompt)
        problems = self._blind_problems(answer, valid_ids)
        if problems and not answer.startswith("O TrendBot analisa exclusivamente"):
            answer = self._generate(prompt + "\n\nRascunho a corrigir:\n" + answer +
                                    "\n\nReescreva a resposta e corrija: " + "; ".join(problems) + ".")
            problems = self._blind_problems(answer, valid_ids)
        return answer, problems

    def _blind_request(self, question: str) -> str:
        if self._estimate:
            return (f"{question}\n\nA pergunta pede um dado de desempenho que você não tem. "
                    "Responda com uma estimativa baseada só no conteúdo dos vídeos do contexto: "
                    "indique quais vídeos ou tipos de vídeo provavelmente se destacam, explique os "
                    "elementos do conteúdo que sustentam a estimativa e dê o grau de confiança. "
                    "Não escreva números de desempenho.")
        return question

    def _blind_answer(self, question: str, history: str) -> str:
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
            return ("Não consegui gerar uma análise que respeitasse as regras do modo cego. "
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
        context = (f"Contagem no corpus: {report['count']} vídeos mencionam '{report['topic']}' "
                   f"nos textos do corpus selecionado. Os exemplos abaixo foram "
                   f"{self.metrics.EXAMPLE_SELECTION}.\n\n---\n\n" +
                   "\n\n---\n\n".join(self.metrics.format_card(card) for card in cards))
        request = (f"Analise o que os vídeos sobre '{report['topic']}' mostram: temas, formatos, "
                   "ganchos, pessoas e padrões de produção, e o que isso sugere para quem quer criar "
                   "conteúdo sobre o tema.")
        answer, problems = self._blind_generate(context, history, request,
                                                {card["id"] for card in cards})
        if problems or answer.startswith("O TrendBot analisa exclusivamente"):
            self._diagnostics["fallback_reason"] = "blind_rules: " + "; ".join(problems)
            return self._present_topic_report(report)
        self._diagnostics["route"] = "topic_analysis"
        return (f"Encontrei {report['count']} vídeos que mencionam '{report['topic']}' nos textos "
                f"do corpus selecionado. A análise abaixo usa {len(cards)} exemplos "
                f"{self.metrics.EXAMPLE_SELECTION}.\n\n{answer}")

    def _generate(self, prompt: str) -> str:
        started = time.perf_counter()
        request_data = {"model": self.model_name, "prompt": prompt, "stream": False,
                        "keep_alive": self.keep_alive,
                        "options": {"temperature": self.temperature,
                                    "num_predict": self.max_tokens}}
        if self.blind:
            request_data["options"]["num_ctx"] = BLIND_CONTEXT_WINDOW
        payload = json.dumps(request_data).encode("utf-8")
        request = urllib.request.Request(f"{self.base_url}/api/generate", data=payload,
                                         headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                return json.loads(response.read().decode("utf-8")).get("response", "").strip()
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
            first_sentence = re.split(r"(?<=[.!?])\s+", summary, maxsplit=1)[0] if summary else ""
            description = (first_sentence if explain and described < 3 and first_sentence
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
        return (f"Encontrei {report['count']} vídeos que mencionam '{report['topic']}' "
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
        self._diagnostics = {"route": "rag"}
        self._estimate = False
        answer = None
        try:
            normalized = re.sub(r"[^\w\s]", "", question.lower()).strip()
            if normalized in {"oi", "ola", "olá", "bom dia", "boa tarde", "boa noite", "quem e voce", "quem é você"}:
                self._diagnostics["route"] = "greeting"
                answer = "TrendBot-BR: análise factual do corpus de vídeos do TikTok no Brasil."
                return answer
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
                    self.chat_history.extend([f"Usuário: {question}",
                                              f"TrendBot: {self._history_text(metric_answer)}"])
                    answer = metric_answer
                    return answer
            if self._estimate:
                self._diagnostics["route"] = "blind_estimate"
            answer = self._answer(question, history)
            if self._estimate and answer != INSUFFICIENT_EVIDENCE_MESSAGE:
                answer = f"{BLIND_ESTIMATE_NOTICE}\n\n{answer}"
            answer = self._with_video_links(answer)
            self.chat_history.extend([f"Usuário: {question}",
                                      f"TrendBot ({self.model_name}): {self._history_text(answer)}"])
            return answer
        finally:
            if self.answer_log is not None and answer is not None:
                self.answer_log.record(question=question, answer=answer,
                                       route=self._diagnostics.get("route", ""),
                                       estimate=self._estimate, mode=self.mode)
            if os.getenv("TRENDBOT_DIAGNOSTICO") == "1":
                self._diagnostics["total_seconds"] = round(time.perf_counter() - started, 3)
                print("[Diagnóstico] " + json.dumps(self._diagnostics, ensure_ascii=False), file=sys.stderr)
