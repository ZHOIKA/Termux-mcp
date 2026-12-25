# Termux MCP

Servidor MCP para diagnóstico ADB e operações explícitas de arquivo no Android. Não expõe shell nem execução arbitrária de comandos.

## Conexão automática com domínio fixo

No Termux, instale as dependências uma vez:

```sh
pkg install python curl cloudflared android-tools
```

Atualize o repositório e execute:

```sh
cd ~/Termux-mcp && git pull && python start.py --connect
```

O modo `--connect` usa `mcp.tavunox.shop` e a porta local 8765 por padrão, compatível com o túnel nomeado existente. Encerre primeiro os processos antigos que ocupam essa porta. Na primeira execução, se o arquivo `~/.config/termux-mcp/cloudflare-token` ainda não existir, o programa solicita o token do túnel sem exibi-lo e salva com permissão 600. Utilize um token renovado caso o anterior tenha sido exposto. O Bearer MCP é uma credencial separada, preservada em `~/.config/termux-mcp/bearer.token`.

O programa inicia o servidor MCP deste repositório (não a API REST do pacote pip), verifica localmente a autenticação e o initialize, inicia o Cloudflare Tunnel e verifica o endpoint HTTPS. Requisições sem chave devem retornar 401 ou 403 externamente; uma chave incorreta deve retornar 401. O programa não altera DNS nem WAF. O túnel precisa apontar para `http://127.0.0.1:8765` e permitir POST autenticado em `/mcp`.

O endpoint só é anunciado como verificado após initialize autenticado retornar 200. Ctrl+C encerra os processos iniciados pelo programa. A inclusão do endpoint e do Bearer em um cliente MCP compatível é uma etapa separada; não há registro automático no ChatGPT.

## OAuth do ChatGPT (domínio fixo)

Atualize o repositório, encerre a instância antiga e inicie novamente com `python start.py --connect`. A integração OAuth está disponível exclusivamente no domínio fixo mcp.tavunox.shop. Os clientes Bearer existentes continuam funcionando.

Na criação do plugin, escolha OAuth, cliente definido pelo usuário, ID `termux-chatgpt`, método de autenticação do endpoint de token `none`, sem segredo, escopo `termux.access`. Copie a URL de callback **exata** exibida pelo ChatGPT. No Termux, execute:

```sh
python oauth.py pair --redirect 'COLE_A_URL_DE_CALLBACK_AQUI'
```

A chave de pareamento é válida por 10 minutos e funciona uma única vez. Digite-a exclusivamente na página de autorização HTTPS do próprio domínio. Não envie a chave para chats ou GitHub. Nunca use o token Cloudflare nessa página.

Metadados: `https://mcp.tavunox.shop/.well-known/oauth-protected-resource` e `https://mcp.tavunox.shop/.well-known/oauth-authorization-server`. Autorização: `https://mcp.tavunox.shop/oauth/authorize`; token: `https://mcp.tavunox.shop/oauth/token`; recurso: `https://mcp.tavunox.shop/mcp`. Sem DCR, CIMD ou OIDC.

Os tokens OAuth ficam persistidos como hashes no banco privado `~/.config/termux-mcp/oauth.sqlite3`; o access token dura uma hora, e o refresh token é rotacionado com validade de 90 dias. Para revogar todos os acessos OAuth, execute `python oauth.py revoke`. Isso não revoga o Bearer antigo. Autorize apenas a sua própria conexão: as ferramentas existentes incluem operações de arquivos via root quando autorizado. O servidor continua exigindo credencial em todas as chamadas MCP.

Teste local: `python -m unittest -v`. O firewall deve permitir que requisições sem credencial a /mcp cheguem ao servidor e recebam 401 com WWW-Authenticate; não remova a autenticação do servidor.

## Pareamento privado com Termux Connect

1. Abra o Site privado Termux Connect e gere uma chave de pareamento. Ela aparece uma única vez; o backend guarda apenas o hash. A chave é separada do Bearer MCP e do token Cloudflare.
2. No Termux, cole a chave no arquivo indicado pelo Site, em `~/.config/termux-mcp/site-sync.token`. O arquivo recebe permissão `600` e a pasta, `700`. Não envie a chave ao GitHub nem a compartilhe.
3. Atualize o repositório e, no uso diário, rode um único comando:

```sh
cd ~/Termux-mcp && git pull && python start.py --auto
```

O modo automático inicia o servidor MCP na porta 8765, abre um Quick Tunnel, valida HTTPS e o Bearer existente, e só então sincroniza `https://<subdomínio>.trycloudflare.com/mcp` com o Site. A sincronização usa a chave local; o servidor valida `initialize` remoto usando o Bearer já cifrado no D1 e altera somente o endpoint. Só aparece “MCP verificado” depois de o Site confirmar. O fluxo não altera regras do Cloudflare.

O túnel e o servidor permanecem ativos até `Ctrl+C`. A URL Quick Tunnel muda ao reiniciar; execute novamente `python start.py --auto` para sincronizá-la.

## Revogar ou renovar a chave

No painel privado, use **Revogar chave** para invalidar a credencial atual ou **Gerar / renovar chave** para substituir. A chave revogada deixa de sincronizar imediatamente, sem mudar o Bearer nem o endpoint salvo. Salve a nova chave no arquivo local antes de usar `--auto`. Para remover a cópia local: `rm ~/.config/termux-mcp/site-sync.token`.

## Túnel nomeado existente

O modo nomeado continua disponível, sem exigir pareamento Quick Tunnel:

```sh
cd ~/Termux-mcp && git pull && python start.py --named-tunnel --hostname mcp.tavunox.shop --port 8765
```

O túnel nomeado existente precisa encaminhar para `http://127.0.0.1:8765`. O Bearer Token fica no arquivo local configurado e o Site conserva o token em armazenamento cifrado. Não apague nem compartilhe o arquivo do Bearer ou o token Cloudflare.

Para abrir um Quick Tunnel sem sincronizar ao Site, mantenha a opção legada:

```sh
python start.py --tunnel
```

## Root

As operações `file_*` chamam um helper Python fixo por `su -c`. A ferramenta não aceita comandos de shell. Na primeira chamada, o KernelSU pode pedir autorização para o Termux; autorize somente se quiser habilitar as operações de arquivo. Sem `su` aprovado, as ferramentas retornam erro sem tentar acesso alternativo.

## Ferramentas

- Diagnóstico: `adb_devices`, `android_model`, `android_version`, `android_battery`, `android_storage`.
- Arquivos: `file_list`, `file_read`, `file_create`, `file_mkdir`, `file_write`, `file_append`, `file_move`, `file_delete`.

As operações aceitam caminhos absolutos e rejeitam segmentos `..`. Leitura é limitada a 256 KiB; escritas e acréscimos, a 1 MiB. Substituir arquivo ou destino exige `confirm_overwrite=true). Apagar exige `confirm_delete=true); apagar diretório não vazio também exige `recursive=true). A raiz `/` não pode ser apagada.

Cada chamada aparece imediatamente no terminal, por exemplo `ChatGPT: file_write /caminho/arquivo iniciando`, seguida de sucesso ou erro e um resumo. O servidor não escreve em log o Bearer Token, a chave de pareamento nem o conteúdo dos arquivos.

## Testes

```sh
python -m unittest -v
```
