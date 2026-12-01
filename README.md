# speakervps

API de transcrição de áudio (speech-to-text) compatível com a OpenAI, rodando localmente na VPS com [faster-whisper](https://github.com/SYSTRAN/faster-whisper) em CPU.

- Endpoint: `https://speakervps.sostenes.biz/v1/audio/transcriptions`
- Health: `GET https://speakervps.sostenes.biz/health`
- Uma chave de API por sistema (SaaS), revogável individualmente.
- Fila interna: as transcrições rodam uma por vez (`MAX_CONCURRENT`), e as demais esperam até o limite de `MAX_QUEUE` (no total) e `MAX_QUEUE_PER_CLIENT` (por chave).

Só essas duas rotas ficam expostas pelo Traefik. As outras retornam 404.

## Uso

Funciona com o SDK oficial da OpenAI. Basta trocar `baseURL` e a chave:

```js
import OpenAI from "openai";

const stt = new OpenAI({
  baseURL: "https://speakervps.sostenes.biz/v1",
  apiKey: process.env.SPEAKERVPS_API_KEY,
});

const r = await stt.audio.transcriptions.create({
  file: fs.createReadStream("audio.ogg"),
  model: "whisper-1",           // qualquer valor é aceito; o modelo é definido no servidor
  language: "pt",               // opcional
  response_format: "verbose_json",
});
```

```bash
curl https://speakervps.sostenes.biz/v1/audio/transcriptions \
  -H "Authorization: Bearer $SPEAKERVPS_API_KEY" \
  -F file=@audio.ogg -F model=whisper-1 -F response_format=text
```

Parâmetros (multipart): `file` (obrigatório), `model`, `language`, `prompt`, `temperature` e `response_format` (`json` | `text` | `verbose_json` | `srt` | `vtt`). Aceita os formatos que o FFmpeg/PyAV decodifica: ogg/opus (áudio do WhatsApp), mp3, m4a, wav, webm etc. O limite é de 25 MB por arquivo.

Erros seguem o formato da OpenAI: `{"error": {"message", "type", "code"}}`. Os códigos usados são `401` (chave), `400` (áudio inválido, longo demais ou parâmetro inválido), `413` (arquivo grande demais), `429` (limite da chave) e `503` (fila cheia).

## Console (chaves e consumo)

`https://speakervps.sostenes.biz/console`: painel do administrador para criar, renomear e revogar chaves e acompanhar o consumo (minutos transcritos, requisições, erros e tempo médio, por chave e por período). A página inicial (`/`) apresenta o projeto.

- **Primeiro acesso:** entre com `ADMIN_BOOTSTRAP_USER` / `ADMIN_BOOTSTRAP_PASSWORD` do `.env`. O painel obriga a definir uma senha nova (e permite trocar o nome de usuário) e a ativar o 2FA (TOTP), e então mostra 10 códigos de recuperação de uso único. Depois disso, as credenciais iniciais deixam de valer e podem ser apagadas do `.env`.
- **Chaves:** a chave completa aparece uma única vez, na criação. O servidor guarda só o hash SHA-256. Revogar é imediato e mantém o histórico de consumo.
- **Perdeu o acesso** (senha e 2FA): no servidor, `docker compose exec speakervps python -m app.cli reset-admin` gera uma senha temporária e força uma nova configuração do 2FA.

## Deploy

```bash
cp .env.example .env               # ajuste o modelo, os limites e o admin inicial
./scripts/init-secrets.sh          # chave que cifra os segredos de 2FA no banco
docker compose up -d --build
```

Requisitos: a rede Docker externa `proxy` com o Traefik (resolver `letsencrypt`) e o DNS de `speakervps.sostenes.biz` apontando direto para a VPS, sem proxy do Cloudflare, porque o certificado usa o desafio TLS-ALPN.

Na primeira subida, o modelo é baixado do Hugging Face para o volume `models`.

## Configuração (`.env`)

| Variável | Padrão | Descrição |
|---|---|---|
| `WHISPER_MODEL` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3-turbo`, `large-v3` |
| `WHISPER_COMPUTE_TYPE` | `int8` | Quantização (int8 é a melhor opção em CPU) |
| `WHISPER_CPU_THREADS` | `3` | Threads usadas por transcrição |
| `DEFAULT_LANGUAGE` | `pt` | Usado quando o cliente não envia `language`; vazio = detecção automática |
| `MAX_CONCURRENT` | `1` | Transcrições simultâneas |
| `MAX_QUEUE` | `20` | Requisições que podem esperar na fila antes de responder 503 |
| `MAX_QUEUE_PER_CLIENT` | `10` | Requisições simultâneas por chave antes de responder 429 |
| `MAX_UPLOAD_MB` | `25` | Tamanho máximo do arquivo |
| `MAX_AUDIO_SECONDS` | `900` | Duração máxima do áudio |
| `WHISPER_MODEL_REVISION` | commit fixado | Revisão do modelo no Hugging Face |
| `HF_HUB_OFFLINE` | `0` | Use `1` depois do primeiro download |

Modelos maiores erram menos, mas são mais lentos e usam mais RAM. Com o `small`, o container ocupa cerca de 700 MB (limite configurado de 2 GB).

## Segurança

| Camada | Controle |
|---|---|
| Borda (Traefik) | Só `POST /v1/audio/transcriptions` e `GET /health` são roteados; TLS Let's Encrypt; HSTS/nosniff (`secureHeaders-global`); rate limit por IP (`ratelimit-api`) |
| Antes de ler o corpo ([app/security.py](app/security.py)) | Chave verificada só pelos headers (um upload sem chave nunca é lido); `Content-Length` acima do limite → 413; corpo *chunked* é cortado ao passar do limite; outras rotas → 404 |
| Chaves | Aleatórias de 192 bits, guardadas apenas como SHA-256, comparação em tempo constante; revogação imediata (cache em memória recarregado) |
| Console | Senha com Argon2id; 2FA TOTP obrigatório (com proteção contra replay) e códigos de recuperação; troca de senha e de 2FA forçada no primeiro acesso; bloqueio por conta (backoff até 24 h) e por IP; sessão em cookie `__Host-` HttpOnly/Secure/SameSite=Strict, com expiração por inatividade (30 min) e absoluta (12 h); token CSRF e checagem de `Origin` em todo POST; alterações de conta pedem senha e TOTP; segredo TOTP cifrado (Fernet) com chave fora do banco; trilha de auditoria na tabela `audit` |
| HTML | CSP sem `unsafe-inline` (`default-src 'none'`), `frame-ancestors 'none'`, `no-store` no console, fontes e scripts servidos localmente (nenhuma requisição a terceiros) |
| Áudio ([app/audio.py](app/audio.py)) | Allowlist de formatos (ogg, mp3, wav, mp4/m4a, webm, flac, aac, amr); duração somada pelos pacotes **sem decodificar**, limitada a `MAX_AUDIO_SECONDS` (um Opus de 25 MB pode ter ~9 h) |
| Entradas | `language` validado contra a lista do Whisper, `temperature` 0–1, `prompt` ≤ 1000 caracteres, `response_format` fechado |
| Abuso | Fila global (503) e por chave (429); `--limit-concurrency 64` no uvicorn |
| Container | Usuário sem privilégio (uid 10001), rootfs somente leitura, `/tmp` em tmpfs de 600 MB, `cap_drop: ALL`, `no-new-privileges`, limite de 256 PIDs / 3 CPUs / 2 GB; sem pip/setuptools na imagem final; sem header `Server` |
| Supply chain | Todas as dependências fixadas em `constraints.txt`; commit do modelo fixado (`WHISPER_MODEL_REVISION`); `HF_HUB_OFFLINE=1` depois do primeiro download |
| Logs | Registram cliente, tamanho, duração e tempo; nunca o áudio, o texto ou a chave |

Para auditar de novo:

```bash
docker run --rm -v "$PWD/constraints.txt":/c.txt:ro python:3.12-slim \
  sh -c "pip install -q pip-audit && pip-audit -r /c.txt --no-deps --disable-pip"
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy image --ignore-unfixed speakervps:local
```

Rebuilds (`docker compose build`) puxam a imagem base mais nova e aplicam `apt-get upgrade`, então refaça o build periodicamente para pegar correções do Debian.

Limitações conhecidas:
- O container fica na rede `proxy`, que é compartilhada. Outros containers alcançam a porta 8000 direto, mas a autenticação e o gate de rotas também valem nesse caminho.
- Um upload acima do limite com `Content-Length` é recusado pelo app antes do corpo terminar. O Traefik reporta isso ao cliente como 502, em vez de 413.

## Desenvolvimento

```bash
pip install -r requirements-dev.txt -c constraints.txt
pytest
```

Os testes usam um modelo falso. Para rodá-los, não é preciso baixar o Whisper.

`constraints.txt` fixa todas as dependências na versão testada. O `av` está travado em 15.1.0 porque o faster-whisper 1.2.1 é incompatível com versões mais novas do PyAV.
