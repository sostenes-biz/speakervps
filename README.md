<div align="center">

# 🎙️ speakervps

**Transcrição de áudio com Whisper na sua própria VPS. Só CPU, sem GPU e sem pagar por minuto.**

Uma API compatível com a OpenAI (`/v1/audio/transcriptions`), com painel para criar chaves e acompanhar o consumo. Instalação em um comando.

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.12-blue.svg)
![Docker](https://img.shields.io/badge/docker-compose-2496ED.svg)
![CPU only](https://img.shields.io/badge/hardware-CPU%20only-orange.svg)
[![Site](https://img.shields.io/badge/site-speakervps.sostenes.biz-black.svg)](https://speakervps.sostenes.biz)

**[🌐 Veja rodando](https://speakervps.sostenes.biz)**

[Início rápido](#-início-rápido) · [Como usar](#-como-usar-a-api) · [Custo](#-quanto-você-economiza) · [Console](#-console-chaves-e-consumo) · [Configuração](#-configuração) · [Segurança](#-segurança) · [English](README.en.md)

</div>

---

## Para quem é

Para quem precisa transcrever áudio (notas de voz do WhatsApp, reuniões, atendimentos) e:

- quer **testar uma ideia com custo baixo**, sem cartão e sem conta em API paga;
- **não tem acesso** à API da OpenAI, ou não quer depender dela;
- precisa que o áudio **fique no próprio servidor**;
- tem vários sistemas e quer **uma chave por sistema**, com consumo separado.

É uma contribuição para a comunidade: desenvolvedores e empresários podem instalar, testar e adaptar de graça.

## O que você ganha

| | |
|---|---|
| 🔌 **Compatível com a OpenAI** | Use o SDK oficial (ou `curl`) trocando só a `baseURL` e a chave. |
| 🧠 **Whisper local** | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) em CPU, com quantização `int8`. O modelo é baixado sozinho no primeiro start. |
| 🖥️ **Console web** | Crie, renomeie e revogue chaves. Veja minutos transcritos, requisições, erros e tempo médio por chave e por período. |
| 🔑 **Uma chave por sistema** | Revogação imediata, sem afetar os outros sistemas. |
| 🚦 **Fila e limites** | Controle de concorrência, fila global e por chave, tamanho e duração máximos. |
| 🔒 **Seguro por padrão** | HTTPS automático, 2FA no console, container sem privilégios, áudio nunca gravado em log. |
| 📦 **Instalação simples** | `./install.sh` configura proxy, HTTPS, segredos e sobe tudo. |

Formatos de resposta: `json`, `text`, `verbose_json`, `srt` e `vtt`. Aceita ogg/opus (WhatsApp), mp3, m4a, wav, webm, flac, aac e amr.

## 🚀 Início rápido

**Você precisa de:**

- uma VPS Linux com **Docker** e **Docker Compose v2**;
- um **domínio** com registro DNS (A/AAAA) apontando para ela;
- portas **80 e 443** livres (ou um Traefik já rodando, veja abaixo);
- espaço para o modelo (cerca de 500 MB no `small`) e RAM suficiente (o `small` ocupa cerca de 700 MB).

```bash
git clone https://github.com/sostenes-biz/speakervps.git
cd speakervps
./install.sh
```

O instalador pergunta o **domínio**, o **diretório de instalação** e o **usuário administrador**. Depois ele:

1. escolhe o proxy reverso: **Caddy** embutido, com HTTPS automático, numa VPS limpa, ou o **Traefik** que já roda no servidor, detectando rede e certresolver;
2. gera o `.env`, a chave de criptografia (`secrets/app_secret`) e uma senha inicial aleatória;
3. constrói e sobe o serviço (o primeiro start baixa o modelo);
4. mostra a URL do console, o usuário e a senha do primeiro acesso.

Sem perguntas (para automação):

```bash
./install.sh --domain stt.exemplo.com --dir /opt/speakervps --admin admin --proxy caddy --yes
```

Opções: `--domain`, `--dir`, `--admin`, `--proxy caddy|traefik`, `--traefik-network`, `--certresolver`, `-y/--yes`. Veja `./install.sh --help`.

**Depois de instalar:**

1. Abra `https://SEU_DOMINIO/console` e entre com o usuário e a senha mostrados no fim da instalação.
2. Defina uma senha nova e ative o 2FA (TOTP). Guarde os 10 códigos de recuperação.
3. Crie uma chave de API. Ela aparece **uma única vez**, então copie.
4. Teste:

```bash
curl https://SEU_DOMINIO/health
# {"status":"ok"}   (503 "loading" enquanto o modelo carrega)
```

## 🧪 Como usar a API

**Endpoint:** `POST https://SEU_DOMINIO/v1/audio/transcriptions`, com `Authorization: Bearer SUA_CHAVE`.

### curl

```bash
curl https://SEU_DOMINIO/v1/audio/transcriptions \
  -H "Authorization: Bearer $SPEAKERVPS_API_KEY" \
  -F file=@audio.ogg \
  -F model=whisper-1 \
  -F language=pt \
  -F response_format=text
```

### Node.js (SDK oficial da OpenAI)

```js
import fs from "fs";
import OpenAI from "openai";

const stt = new OpenAI({
  baseURL: "https://SEU_DOMINIO/v1",
  apiKey: process.env.SPEAKERVPS_API_KEY,
});

const r = await stt.audio.transcriptions.create({
  file: fs.createReadStream("audio.ogg"),
  model: "whisper-1", // qualquer valor é aceito; o modelo é definido no servidor
  language: "pt",     // opcional
  response_format: "verbose_json",
});
console.log(r.text);
```

### Python (SDK oficial da OpenAI)

```python
from openai import OpenAI

client = OpenAI(base_url="https://SEU_DOMINIO/v1", api_key="SUA_CHAVE")

with open("audio.ogg", "rb") as f:
    r = client.audio.transcriptions.create(model="whisper-1", file=f, language="pt")
print(r.text)
```

### n8n, Make e outras ferramentas

Use o nó de HTTP Request: `POST` com corpo `multipart/form-data`, campo `file` (binário) e o header `Authorization: Bearer ...`. Qualquer ferramenta que permita trocar a URL base da OpenAI também funciona.

### Parâmetros (multipart)

| Campo | Obrigatório | Descrição |
|---|---|---|
| `file` | sim | O áudio, até 25 MB e 15 minutos (configurável) |
| `model` | não | Aceito por compatibilidade. O servidor usa o `WHISPER_MODEL` |
| `language` | não | Código do idioma (`pt`, `en`, `es`...). Sem ele, usa `DEFAULT_LANGUAGE` |
| `prompt` | não | Dica de contexto ou vocabulário, até 1000 caracteres |
| `temperature` | não | De 0 a 1 |
| `response_format` | não | `json` (padrão), `text`, `verbose_json`, `srt` ou `vtt` |

### Erros

Seguem o formato da OpenAI: `{"error": {"message", "type", "code"}}`.

| Status | Significado |
|---|---|
| `400` | Áudio inválido, longo demais ou parâmetro inválido |
| `401` | Chave ausente, inválida ou revogada |
| `413` | Arquivo maior que o limite |
| `429` | Muitas requisições simultâneas para essa chave |
| `503` | Fila cheia (ou modelo ainda carregando) |

> As transcrições rodam uma por vez (`MAX_CONCURRENT`). As demais esperam na fila, até `MAX_QUEUE` no total e `MAX_QUEUE_PER_CLIENT` por chave.

## 💸 Quanto você economiza

A API de transcrição da OpenAI cobra por minuto de áudio. Preços de lista consultados em dezembro de 2026 (confira a [página oficial](https://platform.openai.com/docs/pricing), eles mudam):

| Modelo | Preço por minuto |
|---|---|
| `whisper-1` | US$ 0,006 |
| `gpt-4o-mini-transcribe` | cerca de US$ 0,003 |
| speakervps | US$ 0 por minuto (você paga só a VPS) |

Conta rápida com `whisper-1`: 1.000 minutos por mês custam US$ 6; 100 horas por mês, US$ 36. Se a sua VPS já existe e tem folga, o custo extra é praticamente zero. Se você precisa pagar uma VPS só para isso, a economia aparece a partir de algumas dezenas de horas de áudio por mês.

**Qualidade e velocidade (seja honesto com você mesmo):** o speakervps roda o Whisper `small` em CPU, que é bom para português, mas não vai bater os modelos maiores da OpenAI em áudios difíceis (ruído, sotaque forte, vários falantes). Para teste, protótipo e volume moderado, costuma ser suficiente. Para precisão máxima, avalie um modelo maior (`medium`, `large-v3-turbo`) ou a API paga.

### Meça no seu servidor

O tempo depende da sua CPU, então o repositório traz um script que mede com os seus áudios:

```bash
SPEAKERVPS_URL=https://SEU_DOMINIO SPEAKERVPS_API_KEY=sua_chave \
  python3 scripts/bench.py audio1.ogg audio2.mp3 --language pt --runs 3
```

Ele mostra o tempo mediano e o RTF (tempo de processamento dividido pela duração do áudio; abaixo de 1 é mais rápido que o tempo real). Usa só a biblioteca padrão do Python, e o `ffprobe` (do FFmpeg) é opcional, para ler a duração.

## 🖥️ Console (chaves e consumo)

`https://SEU_DOMINIO/console` é o painel do administrador. A página inicial (`/`) apresenta o projeto.

- **Chaves:** a chave completa aparece só na criação. O servidor guarda apenas o hash SHA-256. Revogar é imediato e mantém o histórico.
- **Consumo:** minutos transcritos, requisições, erros e tempo médio, por chave e por período.
- **Primeiro acesso:** o painel obriga a trocar a senha e ativar o 2FA. Depois disso, as credenciais iniciais deixam de valer.
- **Perdeu o acesso** (senha e 2FA)? No servidor:

```bash
docker compose exec speakervps python -m app.cli reset-admin
```

O comando gera uma senha temporária e força uma nova configuração do 2FA.

## ⚙️ Configuração

Tudo fica no `.env` (gerado pelo instalador). Depois de editar, aplique com `docker compose up -d`.

| Variável | Padrão | Descrição |
|---|---|---|
| `WHISPER_MODEL` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3-turbo`, `large-v3` |
| `WHISPER_MODEL_REVISION` | commit fixado | Revisão do modelo no Hugging Face. **Limpe ao trocar de modelo** |
| `WHISPER_COMPUTE_TYPE` | `int8` | Quantização (`int8` é a melhor opção em CPU) |
| `WHISPER_CPU_THREADS` | `3` | Threads por transcrição |
| `WHISPER_BEAM_SIZE` | `5` | Mais alto = mais preciso e mais lento |
| `DEFAULT_LANGUAGE` | `pt` | Usado quando o cliente não envia `language`. Vazio = detecção automática |
| `MAX_CONCURRENT` | `1` | Transcrições simultâneas |
| `MAX_QUEUE` | `20` | Requisições na fila antes de responder 503 |
| `MAX_QUEUE_PER_CLIENT` | `10` | Requisições simultâneas por chave antes de responder 429 |
| `MAX_UPLOAD_MB` | `25` | Tamanho máximo do arquivo |
| `MAX_AUDIO_SECONDS` | `900` | Duração máxima do áudio |
| `CPU_LIMIT` / `MEMORY_LIMIT` | `3` / `2G` | Limites do container |
| `DISPLAY_TZ` | `America/Sao_Paulo` | Fuso de exibição no console |
| `HF_HUB_OFFLINE` | `0` | Use `1` depois do primeiro download |

**Escolhendo o modelo:** modelos maiores erram menos, mas são mais lentos e usam mais RAM. Comece com o `small` (bom equilíbrio para português). Se a VPS for pequena, use `base` ou `tiny`. Se precisar de mais qualidade e tiver CPU e RAM de sobra, teste `medium` ou `large-v3-turbo`. A velocidade depende da sua CPU, então meça com os seus áudios.

## 🔄 Atualizar e migrar

```bash
git pull && docker compose up -d --build
```

**Migrar de servidor:** copie o `.env`, o `secrets/app_secret` e o volume `<projeto>_data` (banco SQLite com usuário, chaves e consumo). O modelo é baixado de novo.

> ⚠️ Faça backup do `secrets/app_secret`. Sem ele, o 2FA precisa ser configurado de novo.

## 🔒 Segurança

O projeto foi pensado para ficar exposto na internet. Resumo dos controles:

- **Borda:** só as rotas da API, do console e da home são roteadas; as demais retornam 404. TLS automático (Let's Encrypt).
- **Antes de ler o corpo:** a chave é verificada só pelos headers, então um upload sem chave nunca é lido. Corpo acima do limite é cortado.
- **Chaves:** 192 bits aleatórios, guardadas só como SHA-256, comparação em tempo constante.
- **Console:** senha com Argon2id, 2FA TOTP obrigatório com códigos de recuperação, bloqueio por conta e por IP, sessão `__Host-` HttpOnly/Secure/SameSite=Strict, CSRF, auditoria.
- **HTML:** CSP restrita, sem scripts ou fontes de terceiros.
- **Áudio:** allowlist de formatos e duração checada sem decodificar o arquivo inteiro.
- **Container:** usuário sem privilégio, rootfs somente leitura, `cap_drop: ALL`, `no-new-privileges`, limites de CPU, memória e PIDs.
- **Dependências:** todas fixadas em `constraints.txt`, e o commit do modelo também.
- **Logs:** registram cliente, tamanho, duração e tempo. Nunca o áudio, o texto ou a chave.

<details>
<summary>Detalhes, auditoria e limitações conhecidas</summary>

| Camada | Controle |
|---|---|
| Borda (Caddy ou Traefik) | Só as rotas da API, do console e da home são roteadas; TLS Let's Encrypt; corpo limitado no proxy (Caddy) |
| Antes de ler o corpo ([app/security.py](app/security.py)) | Chave verificada só pelos headers; `Content-Length` acima do limite → 413; corpo *chunked* é cortado ao passar do limite; outras rotas → 404 |
| Chaves | Aleatórias de 192 bits, guardadas apenas como SHA-256, comparação em tempo constante; revogação imediata (cache recarregado) |
| Console | Argon2id; 2FA TOTP obrigatório (com proteção contra replay) e códigos de recuperação; troca de senha e de 2FA forçada no primeiro acesso; bloqueio por conta (backoff até 24 h) e por IP; cookie de sessão com expiração por inatividade (30 min) e absoluta (12 h); CSRF e checagem de `Origin` em todo POST; alterações de conta pedem senha e TOTP; segredo TOTP cifrado (Fernet) com chave fora do banco; trilha de auditoria na tabela `audit` |
| HTML | CSP sem `unsafe-inline` (`default-src 'none'`), `frame-ancestors 'none'`, `no-store` no console, recursos servidos localmente |
| Áudio ([app/audio.py](app/audio.py)) | Allowlist de formatos (ogg, mp3, wav, mp4/m4a, webm, flac, aac, amr); duração somada pelos pacotes **sem decodificar**, limitada a `MAX_AUDIO_SECONDS` |
| Entradas | `language` validado contra a lista do Whisper, `temperature` 0–1, `prompt` ≤ 1000 caracteres, `response_format` fechado |
| Abuso | Fila global (503) e por chave (429); `--limit-concurrency 64` no uvicorn |
| Container | uid 10001, rootfs somente leitura, `/tmp` em tmpfs de 600 MB, `cap_drop: ALL`, `no-new-privileges`, 256 PIDs / 3 CPUs / 2 GB; sem pip/setuptools na imagem final; sem header `Server` |
| Supply chain | Dependências fixadas em `constraints.txt`; commit do modelo fixado; `HF_HUB_OFFLINE=1` após o primeiro download |

Para auditar de novo:

```bash
docker run --rm -v "$PWD/constraints.txt":/c.txt:ro python:3.12-slim \
  sh -c "pip install -q pip-audit && pip-audit -r /c.txt --no-deps --disable-pip"
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy image --ignore-unfixed speakervps:local
```

Rebuilds (`docker compose build`) puxam a imagem base mais nova e aplicam `apt-get upgrade`. Refaça o build de tempos em tempos para pegar correções do Debian.

Limitações conhecidas:

- No modo Traefik, o container fica numa rede compartilhada. Outros containers alcançam a porta 8000 direto, mas a autenticação e o gate de rotas também valem nesse caminho.
- Um upload acima do limite com `Content-Length` é recusado pelo app antes do corpo terminar. O Traefik reporta isso ao cliente como 502, em vez de 413.

</details>

Achou uma vulnerabilidade? Abra uma issue sem detalhes sensíveis ou entre em contato com o mantenedor pelo perfil do GitHub.

## 🗂️ Estrutura do projeto

```
app/            API (FastAPI), console web, autenticação, chaves e estatísticas
  main.py       rota /v1/audio/transcriptions, fila e Whisper
  security.py   gate de requisições antes de ler o corpo
  audio.py      validação de formato e duração
  web.py        console e página inicial
scripts/bench.py  benchmark no seu servidor
tests/          testes (usam um modelo falso, sem baixar o Whisper)
install.sh      instalador interativo
compose*.yml    Docker Compose (base + Caddy ou Traefik)
```

## 🛠️ Desenvolvimento

```bash
pip install -r requirements-dev.txt -c constraints.txt
pytest
```

Os testes usam um modelo falso, então não é preciso baixar o Whisper. O `av` está travado em 15.1.0 porque o faster-whisper 1.2.1 é incompatível com versões mais novas do PyAV.

## 🤝 Contribuindo

Issues e pull requests são bem-vindos: bugs, melhorias na documentação, novos exemplos de integração. Rode `pytest` antes de abrir o PR.

## 📄 Licença

[MIT](LICENSE). Use, modifique e distribua à vontade, inclusive em projetos comerciais.

## 🙏 Créditos

Construído sobre [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (CTranslate2), [Whisper](https://github.com/openai/whisper), [FastAPI](https://fastapi.tiangolo.com/) e [Caddy](https://caddyserver.com/).
