# Ideias de uso

Tudo abaixo usa as mesmas três peças: **um arquivo** (foto ou vídeo), **um gatilho** (pasta, agenda, planilha) e, se quiser, **um aviso** para a equipe.

## Live e transmissão
- **OBS – replay buffer**: em *Configurações → Saída → Gravação*, aponte a pasta de replays para uma pasta vigiada pelo `send.py --watch ... --type reels`. Apertou a tecla de salvar replay, o lance vira Reels.
- **OBS – Story do momento**: uma segunda pasta vigiada com `--type story`. O vídeo é cortado em 60 s e ajustado para 9:16 sozinho.
- **vMix**: aponte a pasta de gravação ou de exportação de replays para a pasta vigiada. Cada replay exportado vira post.
- **Fim da live**: o arquivo da gravação vai para uma pasta "melhores momentos", você corta no editor e exporta direto para a pasta vigiada.
- **Aviso no grupo da equipe** (Telegram, Discord, WhatsApp) com o link do post assim que ele sai, para todo mundo compartilhar.

## Negócios e lojas
- **Calendário do mês numa planilha**: data, tipo, link da imagem e legenda. Publicou a planilha como CSV, o `plan` posta na hora certa.
- **Story diário** com horário de funcionamento, cardápio do dia ou promoção relâmpago, programado na planilha.
- **Produto novo**: a equipe solta as fotos numa pasta `carousel/lancamento/`, coloca o arquivo `READY` e o carrossel sai.
- **Imóveis, carros, eventos**: uma pasta por anúncio vira carrossel com a descrição no `caption.txt`.
- **Outro sistema avisando**: sua loja virtual, CRM ou formulário grava o arquivo na pasta de entrada e o post sai sem ninguém abrir o Instagram.

## Reuniões, aulas e eventos
- **Palestra ou reunião gravada**: exporte os trechos curtos para a pasta de Reels.
- **Fotos do evento**: o fotógrafo joga as fotos numa pasta sincronizada com o servidor; cada lote com `READY` vira um carrossel.
- **Agenda da semana** como Story toda segunda às 8h, pela planilha.
- **Igreja, escola, associação**: avisos programados com antecedência, publicados mesmo com todo mundo ocupado no dia.

## Quem edita vídeo
- **Premiere, DaVinci, CapCut, Final Cut**: aponte a exportação para a pasta vigiada. Exportou, publicou.
- **Podcast ou videocast**: cortes verticais numa pasta, um por hora, pela planilha.
- **Vídeo horizontal**: vai para Reels em 1080x1920 com o fundo desfocado (`media.fit = blur`), ou com tarja preta (`pad`), ou cortado (`crop`).

## Segurança no dia a dia
- `igpost off` pausa tudo (fila espera); `igpost on` volta.
- O mesmo arquivo não é publicado duas vezes em 7 dias (configurável).
- `daily_cap` é o seu limite próprio por 24 h, abaixo do limite de 100 da Meta.
- `--test` em qualquer comando confere tudo com o Instagram sem publicar.
