# Post automático no Instagram (API oficial)

[English](README.en.md)

Publica **post no feed, Reels, Story e carrossel** na sua conta do Instagram sozinho, pela **API oficial da Meta**. Você solta o arquivo numa pasta, agenda numa planilha ou manda do seu PC (OBS, vMix, editor de vídeo) e ele sai, com aviso para a equipe se quiser.

- Sem senha do Instagram, sem robô clicando no app, sem biblioteca pirata: só a Graph API oficial.
- Python puro (biblioteca padrão), roda em qualquer servidor Linux com domínio HTTPS.
- Confere e conserta o vídeo antes de enviar: H.264/AAC, Story até 60 s em 1080x1920, corte, fundo desfocado, áudio mudo quando falta.
- Chave liga/desliga, limite de 100 posts em 24 h checado na Meta, bloqueio de post repetido, log em JSON.
- Modo `--test`: confere tudo com o Instagram e **não publica**.

## Como funciona

```
seu arquivo ─► gatilho (pasta / agenda / planilha / PC) ─► servidor
   servidor: confere e ajusta a mídia ─► pasta pública temporária (nome aleatório)
   ─► Instagram baixa e processa (container) ─► publica ─► apaga o arquivo ─► avisa a equipe
```

## O que só você faz (na Meta)

1. Conta do Instagram **profissional** (Empresa ou Criador).
2. Instagram **ligado a uma Página** do Facebook.
3. **Portfólio empresarial** com a Página e o Instagram.
4. **App** no Meta for Developers com as permissões `instagram_basic` e `instagram_content_publish`.
5. **Usuário do sistema** com token que **não expira** (ou token de 60 dias, renovado sozinho).
6. Colar o token no servidor com `igpost token set`.

Passo a passo de onde clicar: [docs/meta-setup.md](docs/meta-setup.md).

## Instalação

No servidor (Debian/Ubuntu):

```sh
git clone https://github.com/magozzx/instagram-autopost.git
cd instagram-autopost
sudo sh deploy/install.sh
sudo nano /etc/igpost/config.json        # public_url, fuso, idioma, avisos
```

No seu servidor web, sirva a pasta temporária em HTTPS ([nginx](deploy/nginx.conf) ou [Caddy](deploy/Caddyfile)). Depois:

```sh
igpost token set                 # cole o token (não aparece na tela)
igpost find-account --save       # acha o ID da conta sozinho
igpost doctor                    # confere tudo sem publicar
igpost post teste.jpg --test     # Instagram aceita a mídia, nada é publicado
igpost post foto.jpg --caption "Primeiro post automático"
```

**Instalação guiada:** o [AGENTS.md](AGENTS.md) (e o [SKILL.md](SKILL.md)) traz o roteiro completo, do servidor ao primeiro post, para quem usa um assistente de programação no terminal: é só entregar o repositório e seguir o que ele pedir.

## Formas de publicar

| Gatilho | Como |
|---|---|
| Pasta no servidor | `systemctl enable --now igpost-watch` e solte arquivos em `/srv/igpost/inbox/{feed,reels,story,auto}`. Legenda num `.txt` com o mesmo nome. |
| Carrossel | uma pasta em `inbox/carousel/` com as fotos/vídeos, `caption.txt` e um arquivo `READY` |
| Do seu PC | `python client/send.py video.mp4 --type reels --caption "..."` |
| Pasta do PC (OBS, vMix, editor) | `python client/send.py --watch "D:/Replays" --type reels` |
| Agenda / planilha | CSV local ou link CSV do Google Planilhas + `igpost-plan.timer` ([exemplo](examples/schedule.example.csv)) |
| Linha de comando | `igpost post arquivo.mp4 --type story` |

Ideias para live, loja, eventos, reuniões e edição de vídeo: [docs/use-cases.md](docs/use-cases.md).

## Avisos para a equipe

Webhook (com assinatura HMAC), Discord, Slack, Telegram, WhatsApp pela Cloud API oficial ou qualquer programa seu (`command`). Exemplos em [examples/notify.examples.json](examples/notify.examples.json). Segredos ficam em arquivos com `chmod 600`, nunca no config.

## No dia a dia

```sh
igpost status          # ligado/desligado, limite usado, últimos eventos
igpost off --reason "feriado"     # pausa tudo; a fila espera
igpost on
igpost check video.mov --type story --out pronto.mp4   # só ajusta o vídeo, sem enviar
```

Log: `/var/lib/igpost/log.jsonl`. Códigos de saída: 0 ok, 3 desligado, 4 limite, 5 repetido, 6 mídia.

## Segurança

- Token só em `/etc/igpost/token` (600, dono `igpost`). O programa recusa arquivo legível por outros usuários e recusa token no `config.json`.
- O token vai no cabeçalho `Authorization`, nunca na URL, e é apagado de qualquer mensagem de erro ou log.
- Arquivo público com nome aleatório de 40 caracteres, apagado logo depois de publicar; sobras são removidas sozinhas.
- `media_publish` nunca é repetido às cegas: se a resposta se perde, ele confere o container antes, para não postar duas vezes.

## Testes

```sh
python3 -m unittest discover -s tests -v
```

Rodam contra uma API simulada (nada vai para o Instagram). Com ffmpeg instalado, testam também o corte e a conversão de vídeo.

## Licença

MIT. Não é um produto da Meta nem do Instagram.
