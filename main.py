#!/usr/bin/env python3
import argparse
import os
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

# Adiciona a raiz do projeto ao sys.path para garantir imports consistentes
DIRETORIO_RAIZ = Path(__file__).resolve().parent
if str(DIRETORIO_RAIZ) not in sys.path:
    sys.path.insert(0, str(DIRETORIO_RAIZ))

from src import (
    TrendBot,
    TrendRetriever,
    TrendDataIngestor,
    limpar_memoria_gpu,
    checar_conexao_ollama,
    resolver_caminho_csv,
    resolver_caminho_db
)
from src.answer_log import AnswerLog
from src.blind_corpus import BlindCorpus
from src.corpus_metrics import CorpusMetrics
from src.config import (BLIND_ANSWER_LOG_DIR, BLIND_CSV_PATH, BLIND_DATA_DIR, BLIND_INDEX_DIR,
                        BLIND_REQUEST_TIMEOUT, DEFAULT_MODEL, DEFAULT_RETRIEVAL_K, FALLBACK_MODELS,
                        OLLAMA_THREADS)
from src.leak_guard import LeakGuard
from src.memory import escolher_modelo
from src.video_facts import DEFAULT_FACTS_PATH


def main():
    parser = argparse.ArgumentParser(description="TrendBot-BR")
    parser.add_argument("--modo", choices=("cego", "completo"), default="cego",
                        help="cego (padrão): sem acesso a métricas de desempenho; "
                             "completo: usa visualizações, curtidas e engajamento do CSV.")
    args = parser.parse_args()
    blind = args.modo == "cego"

    print("\n" + "="*65)
    print("       TRENDBOT-BR - ASSISTENTE INTELIGENTE DO TIKTOK        ")
    print("="*65 + "\n")

    if blind:
        csv_path = BLIND_CSV_PATH
        db_dir = BLIND_INDEX_DIR
        if not os.path.exists(csv_path):
            print(f"Corpus cego não encontrado em '{csv_path}'.")
            print("Execute: python scripts/gerar_corpus_cego.py")
            sys.exit(1)
        answer_log = AnswerLog(BLIND_ANSWER_LOG_DIR, corpus_manifest=BLIND_DATA_DIR / "manifesto.json",
                               project_root=DIRETORIO_RAIZ)
        # Daqui em diante, abrir o dataset original ou acessar a internet dá erro. O cache de
        # nomes guarda só nomes de pessoas tirados das descrições, sem métricas.
        LeakGuard(DIRETORIO_RAIZ, [csv_path, db_dir, answer_log.path, answer_log.directory / "manifesto.csv",
                                   DEFAULT_FACTS_PATH]).install()
        print("[Modo cego] O TrendBot não tem acesso a visualizações, curtidas, comentários, "
              "compartilhamentos nem engajamento.")
        print("[Modo cego] Trava ligada: o programa não consegue abrir o dataset original nem a internet.")
    else:
        answer_log = None
        csv_path = str(DIRETORIO_RAIZ / "data" / "corpus_pesquisa_5000.csv")
        db_dir = resolver_caminho_db()

    # 1. Indexa apenas o corpus selecionado e auditado.
    index_path = os.path.join(db_dir, "indice_ollama.sqlite")
    if not os.path.exists(index_path) or not TrendRetriever.index_complete(db_dir):
        if not os.path.exists(csv_path):
            print(f"Corpus selecionado não encontrado em '{csv_path}'.")
            print("Execute scripts/preparar_corpus.ps1 antes de iniciar o TrendBot.")
            sys.exit(1)

        print(f"[Setup] Criando base vetorial a partir de '{csv_path}'...")
        ingestor = TrendDataIngestor(csv_path=csv_path, persist_directory=db_dir, nrows=None, blind=blind)
        ingestor.load_and_index()
    else:
        print(f"[Setup] Banco vetorial detectado em '{db_dir}'. Inicializando...")

    # 2. Configura a busca semântica
    retriever_system = TrendRetriever(persist_directory=db_dir)
    retriever = retriever_system.get_retriever(k=DEFAULT_RETRIEVAL_K)

    # 3. Verificação de Conectividade com o Ollama
    if not checar_conexao_ollama():
        print("⚠️  Aviso: O serviço do Ollama não está ativo em http://localhost:11434.")
        print("💡 Para iniciar o Ollama no Windows:")
        print("   - Abra o aplicativo 'Ollama' pelo Menu Iniciar, OU")
        print("   - Em um terminal, execute: ollama serve\n")

    # 4. Escolhe o modelo: o leve configurado ou, se não estiver baixado, outro instalado.
    model, warning = escolher_modelo(DEFAULT_MODEL, FALLBACK_MODELS)
    if warning:
        print(f"⚠️  {warning}")
    print(f"[Modelo] {model} | até {BLIND_REQUEST_TIMEOUT} s por resposta | {OLLAMA_THREADS} threads de CPU "
          "(mude com TRENDBOT_MODELO, TRENDBOT_TIMEOUT e TRENDBOT_THREADS)")
    if blind:
        answer_log.context["modelo"] = model
        bot = TrendBot(retriever=retriever, metrics=BlindCorpus(csv_path), mode="cego",
                       answer_log=answer_log, model=model)
    else:
        bot = TrendBot(retriever=retriever, metrics=CorpusMetrics(csv_path), model=model)

    # 5. Carrega o modelo antes da primeira pergunta, para ela não pagar esse tempo.
    print(f"[Modelo] Carregando {model} na memória (pode levar até 3 minutos)...", flush=True)
    bot.on_progress = lambda message: print(f"  {message}...", flush=True)
    seconds = bot.warm_up()
    if seconds >= 0:
        print(f"[Modelo] Pronto em {seconds:.0f} s.")
    else:
        print("[Modelo] Não consegui carregar o modelo agora; a primeira resposta pode demorar mais.")

    # 6. Loop do Chat Interativo
    print("="*65)
    print(f" TrendBot-BR Online com [{bot.model_name.upper()}]!")
    print(" Comandos úteis:")
    print("   - 'sair', 'exit' ou 'quit' : Encerra a conversa")
    if answer_log is not None:
        print(f" Respostas registradas em: {answer_log.path}")
    print("="*65 + "\n")

    try:
        _chat(bot)
    finally:
        if answer_log is not None and answer_log.close():
            print("Sessão fechada. Para comparar com o dataset original: python scripts/ver_gabarito.py")


def _chat(bot):
    while True:
        try:
            prompt_str = f"Você [{bot.model_name}]: "
            user_input = input(prompt_str).strip()

            if not user_input:
                continue

            if user_input.lower() in ['sair', 'exit', 'quit']:
                print("\nTrendBot-BR: Falou, valeu pelo papo! Nos vemos na FY.\n")
                limpar_memoria_gpu(bot.model_name)
                break

            print(f"TrendBot-BR [{bot.model_name}] (Pesquisando as trends...)")
            response = bot.ask(user_input)
            print(f"\nTrendBot-BR [{bot.model_name}]:\n{response}\n")
            
        except KeyboardInterrupt:
            print("\nEncerrando o chat...")
            limpar_memoria_gpu(bot.model_name)
            break
        except Exception as e:
            msg = str(e)
            if "10061" in msg or "Failed to establish a new connection" in msg or "Connection refused" in msg:
                print(f"\n❌ Erro de conexão com o Ollama: O serviço não está respondendo em http://localhost:11434.")
                print("💡 Certifique-se de que o Ollama está rodando (`ollama serve` ou abra o app Ollama).\n")
            else:
                print(f"\n❌ Erro durante a execução: {e}\n")


if __name__ == "__main__":
    main()
