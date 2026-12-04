# Termux MCP

Servidor MCP independente para diagnóstico ADB no Android. Sem dependências Python externas.

## Instalar e iniciar

No Termux, sem su:

```sh
pkg install git python android-tools cloudflared -y
git clone https://github.com/ZHOIKA/Termux-mcp.git
cd Termux-mcp
python start.py --tunnel
```

O repositório é privado; autentique-se no GitHub para clonar. Para uso apenas local, execute `python start.py`.

O inicializador cria uma chave nova a cada execução, usa a porta 8765, corrige o cabeçalho Host do Cloudflare, valida o initialize do MCP com e sem chave e imprime endpoint e token somente após os testes. Ctrl+C encerra os processos iniciados. Se a porta estiver ocupada, use --port 8766.

## Ferramentas

- adb_devices
- android_model
- android_version
- android_battery
- android_storage

O ADB deve estar previamente pareado e conectado. Não há shell arbitrário, acesso a arquivos privados, comandos root ou ferramentas de alteração. A conexão HTTPS requer Bearer Token. Não publique tokens, não execute como root e encerre o túnel após o uso. Feche a instância antiga do termux-mcp e revogue o token anterior exposto.

## ChatGPT

O endpoint é MCP HTTP JSON-RPC stateless. Use um cliente MCP que permita configurar URL e cabeçalho Authorization: Bearer. Criar o túnel não instala uma integração no ChatGPT; a disponibilidade de clientes e autenticação depende do produto. O túnel gratuito é temporário e muda de endereço a cada execução.

## Testes

```sh
python -m unittest -v
```

Versão inicial experimental, não testada em aparelho físico neste ambiente.
