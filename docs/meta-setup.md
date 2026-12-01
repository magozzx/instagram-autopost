# Configuração na Meta (o que só você pode fazer)

Esses passos pedem o seu login no Instagram, no Facebook ou no Meta for Developers. Ninguém consegue fazer por você: o resto (servidor, código, testes) já está pronto no pacote.

A Meta muda os nomes dos menus de vez em quando. Se algum botão estiver com outro nome, procure pelo que ele faz.

## Lista rápida

| # | O que fazer | Onde | Tempo |
|---|---|---|---|
| 1 | Passar o Instagram para conta **profissional** (Empresa ou Criador de conteúdo) | App do Instagram | 2 min |
| 2 | **Ligar** o Instagram a uma **Página do Facebook** | App do Instagram ou Meta Business Suite | 3 min |
| 3 | Ter um **portfólio empresarial** (Gerenciador de Negócios) com a Página e o Instagram dentro | business.facebook.com | 5 min |
| 4 | Criar um **app** no Meta for Developers, ligado a esse portfólio | developers.facebook.com | 5 min |
| 5 | Dar ao app as permissões `instagram_basic` e `instagram_content_publish` (e `pages_show_list`, `pages_read_engagement`) | Painel do app | 3 min |
| 6 | Criar um **usuário do sistema** e gerar o **token que não expira** | Configurações do negócio | 5 min |
| 7 | Colar o token no servidor com `igpost token set` (o texto não aparece na tela) | Terminal | 1 min |

Depois disso: `igpost find-account --save` descobre o ID da conta sozinho e `igpost doctor` confere tudo.

---

## Caminho A (recomendado): token de usuário do sistema, não expira

### 1. Conta profissional
No app do Instagram: **Perfil → menu ☰ → Configurações e privacidade → Tipo de conta e ferramentas → Mudar para conta profissional**. Escolha *Empresa* ou *Criador de conteúdo*. Conta pessoal não publica pela API.

### 2. Página do Facebook ligada
No app do Instagram: **Editar perfil → Página → Conectar ou criar**. Pode ser uma Página nova, vazia, só para isso. Também dá para ligar pela Meta Business Suite em **Configurações → Contas → Contas do Instagram**.

### 3. Portfólio empresarial
Em **business.facebook.com**, crie um portfólio se ainda não tiver. Em **Configurações → Contas**, adicione a **Página** e a **conta do Instagram**.

### 4. App no Meta for Developers
1. Entre em **developers.facebook.com** com o seu Facebook e aceite os termos de desenvolvedor, se pedir.
2. **Meus apps → Criar app**. No caso de uso, escolha a opção de gerenciar conteúdo/mensagens do Instagram ou "Outro" → tipo **Empresa**.
3. Ligue o app ao seu **portfólio empresarial**.
4. No painel do app, adicione o produto **Instagram** e escolha a configuração da API **com login do Facebook**.

### 5. Permissões
O app precisa de:
- `instagram_basic`
- `instagram_content_publish`
- `pages_show_list` e `pages_read_engagement` (para achar a conta ligada à Página)
- `business_management` (se pedir na hora de gerar o token)

Publicar na **sua própria conta** funciona com o app em modo **Desenvolvimento**, porque você tem papel no app e no negócio. Para publicar em contas de **outras pessoas** é preciso passar pela **Análise do App** da Meta e pedir **Acesso Avançado**.

### 6. Usuário do sistema e token
1. **business.facebook.com → Configurações → Usuários → Usuários do sistema → Adicionar**. Dê um nome (ex.: `publicador`) e o papel **Administrador**.
2. **Atribuir ativos**: marque o **app** (controle total), a **Página** e a **conta do Instagram** (controle total / gerenciar conteúdo).
3. **Gerar novo token**: escolha o app, validade **Nunca**, marque as permissões do passo 5 e gere.
4. Copie o token (começa com `EAA`). Ele aparece uma vez só. Não mande por chat nem por e-mail.

### 7. Token no servidor
No terminal do servidor:

```
igpost token set
```

Cole o token e aperte Enter. Nada aparece na tela; o arquivo fica com permissão 600, só o serviço lê.

---

## Caminho B: token de 60 dias, sem Página do Facebook

Serve para quem não quer criar Página. O token (começa com `IGAA`) vale 60 dias e o `igpost` renova sozinho (toda semana pelo timer, e antes de publicar quando ele tem mais de 20 dias). Se o servidor ficar desligado por mais de 60 dias, gere outro.

1. Conta **profissional** (passo 1 acima).
2. App no Meta for Developers (passo 4), adicionando o produto **Instagram** com a configuração da API **com login do Instagram**.
3. Permissões: `instagram_business_basic` e `instagram_business_content_publish`.
4. Em **Gerar tokens de acesso**, clique em **Adicionar conta**, entre com o Instagram e gere o token.
5. No servidor: `igpost token set` e cole.

---

## O que nunca fazer
- Colocar o token no código, no `config.json`, em planilha ou em mensagem.
- Dar à conta de teste um token de outra pessoa.
- Desligar a verificação de duas etapas do Facebook para "facilitar".

## Se der erro
| Mensagem | Causa provável |
|---|---|
| `find-account` não acha nenhuma conta | Instagram não está ligado à Página, ou o usuário do sistema não recebeu a Página/Instagram como ativo |
| `(#10) Application does not have permission` | Falta `instagram_content_publish` no token |
| `Invalid OAuth access token` (code 190) | Token copiado errado, revogado, ou o de 60 dias venceu |
| `Media download has failed` (9004) | O Instagram não conseguiu baixar o arquivo: confira `public_url` com `igpost doctor` (precisa ser HTTPS público) |
| `limit reached` | Passou de 100 publicações em 24 h; o item fica na fila e sai sozinho depois |
