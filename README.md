# Termux MCP

Servidor MCP para diagnóstico ADB e operações explícitas de arquivo no Android. Não expõe shell nem execução arbitrária de comandos.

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
cd ~/Termux-mcp && git pull && python start.py --named-tunnel --hostname mcp.tavunox.shop --port 3000
```

O túnel nomeado existente precisa encaminhar para `http://127.0.0.1:3000`. O Bearer Token fica no arquivo local configurado e o Site conserva o token em armazenamento cifrado. Não apague nem compartilhe o arquivo do Bearer ou o token Cloudflare.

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
