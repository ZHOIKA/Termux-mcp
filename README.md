# Termux MCP

Servidor MCP para diagnóstico ADB no Android. Sem dependências Python externas.

## Instalar

No Termux:

\`\`\`sh
pkg install git python android-tools cloudflared curl -y
git clone https://github.com/ZHOIKA/Termux-mcp.git
cd Termux-mcp
\`\`\`

Se o repositório já estiver clonado, atualize antes:

\`\`\`sh
cd ~/Termux-mcp
git pull
\`\`\`

## Endereço fixo (recomendado)

O modo abaixo usa um túnel Cloudflare nomeado. Depois da configuração inicial, o hostname e o Bearer Token permanecem iguais entre reinicializações.

### Configurar uma vez no Cloudflare

1. No painel Cloudflare, crie um túnel nomeado para o Termux.
2. Adicione um hostname público, por exemplo \`mcp.tavunox.shop\`, apontando para \`http://127.0.0.1:8765\`.
3. Copie o token do túnel e salve-o no Termux sem colocá-lo no chat:

\`\`\`sh
mkdir -p ~/.config/termux-mcp
chmod 700 ~/.config/termux-mcp
read -r -s -p "Token do túnel Cloudflare: " CF_TOKEN
echo
printf '%s\n' "$CF_TOKEN" > ~/.config/termux-mcp/cloudflare-token
unset CF_TOKEN
chmod 600 ~/.config/termux-mcp/cloudflare-token
\`\`\`

### Iniciar

\`\`\`sh
python start.py --named-tunnel --hostname mcp.tavunox.shop
\`\`\`

Na primeira inicialização, o programa cria um Bearer Token persistente em \`~/.config/termux-mcp/bearer.token\` e mostra o valor no terminal. No Site Termux Connect, configure uma vez:

- Endpoint MCP: \`https://mcp.tavunox.shop/mcp\`
- Bearer Token: o valor mostrado na primeira inicialização

Depois disso, o comando acima inicia o servidor e o túnel, valida a conexão externa e mantém os processos ativos. Ctrl+C encerra tudo. Não apague \`bearer.token\`; se ele for removido, será criado outro token e o Site precisará ser atualizado.

## Túnel temporário

Para testes, ainda é possível usar um Cloudflare Quick Tunnel:

\`\`\`sh
python start.py --tunnel
\`\`\`

O Bearer Token permanece salvo, mas o endereço \`trycloudflare.com\` muda a cada execução. Para evitar alterações recorrentes no Site, use o túnel nomeado.

Para uso apenas local, sem túnel:

\`\`\`sh
python start.py
\`\`\`

## Ferramentas

- \`adb_devices\`
- \`android_model\`
- \`android_version\`
- \`android_battery\`
- \`android_storage\`

O ADB deve estar previamente pareado e conectado. O servidor não oferece shell arbitrário, acesso a arquivos privados, comandos root ou ferramentas de alteração. O endpoint exige Bearer Token. Mantenha os arquivos de token privados e encerre o túnel após o uso.

## Testes

\`\`\`sh
python -m unittest -v
\`\`\`

Versão experimental; valide a conexão no seu aparelho antes de depender dela.
