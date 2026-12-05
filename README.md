# Wackie Bot

Bot pessoal para Discord que publica vídeos, fotos e animações de links do YouTube, Instagram e X/Twitter com o comando /wackie.

O bot roda no seu PC Windows. Ele não envia os links para um servidor de download remoto. O suporte às plataformas depende dos extratores do yt-dlp e pode mudar quando os sites mudam.

## Preparar o app do Discord

1. Em Discord Developer Portal, crie uma aplicação e adicione um bot.
2. Copie o token do bot. Não o publique nem o envie para outras pessoas.
3. Em OAuth2/Installation, habilite os escopos bot e applications.commands.
4. Dê ao bot somente as permissões necessárias: ver canais, enviar mensagens e anexar arquivos.
5. Use o link de instalação do portal para adicionar o bot ao seu servidor.

## Instalação local no Windows

Abra o PowerShell na pasta do projeto e execute:

    .\install.ps1

O instalador prepara Python, FFmpeg, Deno e as bibliotecas do bot, pergunta se deve ler cookies do perfil Firefox, Edge ou Chrome, solicita o token uma vez e guarda-o no Windows Credential Manager. O processo roda sem janela ao entrar na sua conta do Windows.

Após a instalação, o comando /wackie link:<url> aparece nos servidores onde o bot foi instalado. A primeira sincronização de comandos globais do Discord pode levar alguns minutos.

## Instalar em outro PC

Execute esta linha no PowerShell:

    irm https://raw.githubusercontent.com/IgorJFS/Wackie-Bot/main/install.ps1 | iex

O instalador baixa o código e faz a mesma configuração local. O token e os cookies não são enviados ao repositório.

## Gerenciar o bot

    $bot = "$env:LOCALAPPDATA\WackieBot\manage.ps1"
    & $bot -Action Status
    & $bot -Action Stop
    & $bot -Action Start
    & $bot -Action Update

O update usa a versão atual da branch main do repositório configurado. Os logs locais ficam em %LOCALAPPDATA%\WackieBot\logs; eles não incluem o token.

## Funcionamento e limites

- Links aceitos: youtube.com, youtu.be, instagram.com, x.com e twitter.com, sempre em HTTPS.
- O bot envia as mídias que o extrator encontrar, na ordem, em lotes de até dez anexos.
- Sessões de navegador são opcionais. Acesso só funciona enquanto a sessão continuar válida e a plataforma permitir a extração.
- Vídeos grandes são recodificados com FFmpeg; imagens grandes podem ser reduzidas. Se o Discord ainda rejeitar um arquivo, o bot informa e retorna o link original.
- Até dois downloads são processados em paralelo. Cada solicitação usa uma pasta temporária própria, removida ao terminar.
- O bot não tenta contornar controles de acesso nem baixar de domínios arbitrários.

