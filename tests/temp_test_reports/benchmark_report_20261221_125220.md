# 📊 Relatório de Benchmark — TrendBot-BR
**Data da Execução:** 2026-09-03 12:30:00  
**Duração Total:** 45.12s  
**Ambiente:** SO: Linux | GPU: NVIDIA GeForce RTX 4060 Ti (16.0 GB VRAM) | RAM Total: 32.0 GB  
**Configurações RAG:** índice JSON (MMR, k=4, fetch_k=25) | Embeddings: `neuralmind/bert-base-portuguese-cased` | Ollama: `http://localhost:11434` (`keep_alive: 0`)  
**Modelos Avaliados:** `llama3`, `mistral`  
**Base Vetorial:** `/home/renan/LSI/Trend-Bot/data/chroma_db`

---

## 🏆 Resumo Consolidado de Performance

| Modelo | Tempo Médio | Min / Máx | Throughput Est. | Pico VRAM | RAM Média | Taxa Sucesso |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **llama3** | 2.50s | 2.10s / 2.90s | 24.0 pal/s | 5.50 GB | 3.20 GB | 2/2 |
| **mistral** | 3.80s | 3.20s / 4.40s | 14.5 pal/s | 4.80 GB | 3.10 GB | 2/2 |

### 💡 Destaques da Rodada
- 🚀 **Modelo Mais Rápido:** `llama3` (Média de 2.50s por inferência)
- 🧠 **Menor Consumo de VRAM:** `mistral` (Pico de 4.80 GB)
- ⚡ **Maior Throughput:** `llama3` (24.0 palavras/segundo)
- 🎯 **Estabilidade:** 100% de sucesso nas perguntas avaliadas sem falhas de execução.

---

## 🔍 Detalhamento das Avaliações por Pergunta

### 🤖 Modelo: `llama3`

#### [Q1/2] "Quais são as músicas em alta?"
- **Status:** ✅ Sucesso
- **Telemetria:** ⏱️ 2.1s | 🧠 RAM: 3.2 GB | 🎮 VRAM: 5.5 GB | 📏 8 palavras (52 caracteres)

> **Resposta Gerada:**
> As músicas em alta incluem sertanejo e pop viral.

<details>
<summary>📂 Ver Contexto RAG Recuperado (1 Chunks)</summary>

```text
Vídeo ID 123: música sertaneja em alta.
```
</details>

**Avaliação Humana / Auditoria:**
- [ ] Fidelidade (1-5): `___`
- [ ] Eficácia (1-5): `___`
- [ ] Observações: `_____________________________________________`

---

#### [Q2/2] "Qual a capital da França?"
- **Status:** ✅ Sucesso
- **Telemetria:** ⏱️ 2.9s | 🧠 RAM: 3.2 GB | 🎮 VRAM: 5.4 GB | 📏 8 palavras (48 caracteres)

> **Resposta Gerada:**
> Com base no corpus atual, não há informações.

<details>
<summary>📂 Ver Contexto RAG Recuperado (1 Chunks)</summary>

```text
Nenhum contexto recuperado.
```
</details>

**Avaliação Humana / Auditoria:**
- [ ] Fidelidade (1-5): `___`
- [ ] Eficácia (1-5): `___`
- [ ] Observações: `_____________________________________________`

---

### 🤖 Modelo: `mistral`

#### [Q1/1] "Quais são as músicas em alta?"
- **Status:** ✅ Sucesso
- **Telemetria:** ⏱️ 3.8s | 🧠 RAM: 3.1 GB | 🎮 VRAM: 4.8 GB | 📏 4 palavras (23 caracteres)

> **Resposta Gerada:**
> Remixes e pop nacional.

<details>
<summary>📂 Ver Contexto RAG Recuperado (1 Chunks)</summary>

```text
Vídeo ID 123: música sertaneja em alta.
```
</details>

**Avaliação Humana / Auditoria:**
- [ ] Fidelidade (1-5): `___`
- [ ] Eficácia (1-5): `___`
- [ ] Observações: `_____________________________________________`

---
