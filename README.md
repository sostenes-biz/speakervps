# speakervps

API de transcrição de áudio (speech-to-text) compatível com a OpenAI, rodando localmente na VPS com [faster-whisper](https://github.com/SYSTRAN/faster-whisper) em CPU.

- Endpoint: `https://speakervps.sostenes.biz/v1/audio/transcriptions`
- Health: `GET https://speakervps.sostenes.biz/health`
- Uma chave de API por sistema (SaaS), revogável individualmente.
- Fila interna: as transcrições rodam uma por vez (`MAX_CONCURRENT`), e as demais esperam até o limite de `MAX_QUEUE`.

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

Erros seguem o formato da OpenAI: `{"error": {"message", "type", "code"}}`. Os códigos usados são `401` (chave), `400` (áudio inválido), `413` (arquivo grande demais) e `503` (fila cheia).

## Chaves de API

```bash
./scripts/new-key.sh swiftbot      # mostra a chave uma única vez
./scripts/revoke-key.sh swiftbot
docker compose restart speakervps  # aplica a mudança
```

O arquivo `secrets/api_keys` guarda apenas o hash SHA-256 de cada chave e fica fora do git. Para rotacionar uma chave: crie `swiftbot-v2`, atualize o sistema, confirme que funciona e só então revogue `swiftbot`.

## Deploy

```bash
cp .env.example .env               # ajuste o modelo e os limites
./scripts/new-key.sh <sistema>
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
| `MAX_UPLOAD_MB` | `25` | Tamanho máximo do arquivo |

Modelos maiores erram menos, mas são mais lentos e usam mais RAM. Com o `small`, o container ocupa cerca de 700 MB (limite configurado de 2 GB).

## Desenvolvimento

```bash
pip install -r requirements-dev.txt -c constraints.txt
pytest
```

Os testes usam um modelo falso. Para rodá-los, não é preciso baixar o Whisper.

`constraints.txt` fixa todas as dependências na versão testada. O `av` está travado em 15.1.0 porque o faster-whisper 1.2.1 é incompatível com versões mais novas do PyAV.
