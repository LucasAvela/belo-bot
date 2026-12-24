# Bot Pagodeiro

Bot de música para Discord com comandos de barra.

## Preparação

1. Crie um bot no [Discord Developer Portal](https://discord.com/developers/applications) e convide-o para o servidor com os escopos `bot` e `applications.commands` e permissões para conectar e falar em canais de voz.
2. Gere um token em **Bot > Reset Token**. Nunca publique ou compartilhe o token.

## Executar no Windows

No PowerShell, na pasta do projeto:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edite o arquivo `.env` e coloque o token depois de `DISCORD_TOKEN=`. Em seguida:

```powershell
.\.venv\Scripts\python.exe bot.py
```

Para encerrar, pressione `Ctrl+C`. O projeto também aceita `DISCORD_TOKEN` como variável de ambiente; ela tem prioridade sobre o arquivo `.env`.

## Publicar no GitHub e na Discloud

1. Crie um repositório no GitHub e envie os arquivos do projeto, incluindo os quatro arquivos MP3. Não envie `.env`, ambientes virtuais, tokens ou arquivos de cookies.
2. No [painel da Discloud](https://discloud.com/dashboard/github), conecte a conta GitHub e permita o acesso ao repositório.
3. Em **Aplicações > Upload**, escolha **GitHub**, selecione o repositório e a branch.
4. Nas variáveis de ambiente do upload, adicione `DISCORD_TOKEN` com o token do bot e conclua o deploy.
5. Confira os logs da aplicação para verificar se o bot ficou online. Depois de alterar variáveis no painel, faça rebuild ou novo deploy.

O arquivo `discloud.config` configura Python 3.13 e FFmpeg. A Discloud instala as dependências de `requirements.txt`; `davey` está limitado a versões anteriores à 0.2 por incompatibilidade de áudio com discord.py 2.7.1. O yt-dlp instala o Deno e os scripts de desafio JavaScript necessários para o YouTube.

## YouTube: erro de verificação de bot

Se aparecer `Sign in to confirm you’re not a bot`, o YouTube bloqueou a reprodução a partir do IP do bot. O erro também pode ocorrer se os cookies expiraram. Sem cookies, a reprodução pode funcionar em alguns IPs, mas não há garantia.

1. No navegador, abra uma janela privada/anônima e faça login no YouTube. Prefira uma conta secundária: usar cookies de conta no yt-dlp pode resultar em bloqueio temporário ou permanente.
2. Na mesma janela e aba, acesse `https://www.youtube.com/robots.txt`. Exporte os cookies de `youtube.com` no formato **Netscape** usando uma extensão recomendada pelo [guia do yt-dlp](https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp). Feche a janela privada imediatamente depois. Não exporte JSON.
3. Na Discloud, adicione a variável `YOUTUBE_COOKIES_B64` com o conteúdo **inteiro** do arquivo de cookies convertido em Base64 (uma única linha). No PowerShell:

   ```powershell
   [Convert]::ToBase64String([IO.File]::ReadAllBytes("C:\caminho\youtube-cookies.txt"))
   ```

   Copie a saída para a variável de ambiente; não inclua aspas, não cole os cookies no GitHub nem os compartilhe no Discord. Faça rebuild ou novo deploy para aplicar a variável. Se o painel limitar o tamanho das variáveis, use `YOUTUBE_COOKIES` com o caminho de um arquivo Netscape disponível no servidor, desde que ele não seja publicado no GitHub. Localmente, também é possível definir `YOUTUBE_COOKIES` no `.env` com o caminho do arquivo. Se ambas as variáveis estiverem definidas, `YOUTUBE_COOKIES_B64` tem prioridade.
4. Se o YouTube continuar bloqueando, exporte cookies novamente e verifique se o IP da hospedagem não está bloqueado pelo YouTube. Cookies de uma conta podem ser rotacionados e nem sempre resolvem bloqueios de IP. Nunca exponha esses cookies em logs, issues ou mensagens.

## Comandos

Entre em um canal de voz antes de usar os comandos de áudio.

- `/join`: entra no canal de voz.
- `/play`: toca uma música por busca ou link.
- `/next`: adiciona uma música à fila.
- `/stop`: para a música e limpa a fila.
- `/leave`: desconecta o bot.
- `/brunin`, `/dudu`, `/hazel`, `/renan`: tocam os áudios locais.
