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

1. Crie um repositório no GitHub e envie os arquivos do projeto, incluindo os quatro arquivos MP3. Não envie `.env`, ambientes virtuais ou tokens.
2. No [painel da Discloud](https://discloud.com/dashboard/github), conecte a conta GitHub e permita o acesso ao repositório.
3. Em **Aplicações > Upload**, escolha **GitHub**, selecione o repositório e a branch.
4. Nas variáveis de ambiente do upload, adicione `DISCORD_TOKEN` com o token do bot e conclua o deploy.
5. Confira os logs da aplicação para verificar se o bot ficou online. Depois de alterar variáveis no painel, faça rebuild ou novo deploy.

O arquivo `discloud.config` configura Python 3.13 e FFmpeg. A Discloud instala as dependências de `requirements.txt`; `davey` está limitado a versões anteriores à 0.2 por incompatibilidade de áudio com discord.py 2.7.1.

## Comandos

Entre em um canal de voz antes de usar os comandos de áudio.

- `/join`: entra no canal de voz.
- `/play`: toca uma música por busca ou link.
- `/next`: adiciona uma música à fila.
- `/stop`: para a música e limpa a fila.
- `/leave`: desconecta o bot.
- `/brunin`, `/dudu`, `/hazel`, `/renan`: tocam os áudios locais.
