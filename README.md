# Termux MCP

Servidor MCP para diagnóstico ADB e operações explícitas de arquivo no Android. Não expõe shell nem execução arbitrária de comandos.

## Atualizar

No Termux, pare o servidor atual com `Ctrl+C` no terminal onde ele está rodando e execute:

```sh
cd ~/Termux-mcp && git pull && python start.py --named-tunnel --hostname mcp.tavunox.shop --port 3000
```

O túnel nomeado existente precisa encaminhar para `http://127.0.0.1:3000`. O Bearer Token atual permanece no arquivo local configurado; não apague nem compartilhe esse arquivo. O Site conserva o token em seu armazenamento cifrado.

## Root

As operações `file_*` chamam um helper Python fixo por `su -c`. A ferramenta não aceita comandos de shell. Na primeira chamada, o KernelSU pode pedir autorização para o Termux; autorize somente se quiser habilitar as operações de arquivo. Sem `su` aprovado, as ferramentas retornam erro sem tentar acesso alternativo.

## Ferramentas

- Diagnóstico: `adb_devices`, `android_model`, `android_version`, `android_battery`, `android_storage`.
- Arquivos: `file_list`, `file_read`, `file_create`, `file_mkdir`, `file_write`, `file_append`, `file_move`, `file_delete`.

As operações aceitam caminhos absolutos e rejeitam segmentos `..`. Leitura é limitada a 256 KiB; escritas e acréscimos, a 1 MiB. Substituir arquivo ou destino exige `confirm_overwrite=true`. Apagar exige `confirm_delete=true`; apagar diretório não vazio também exige `recursive=true`. A raiz `/` não pode ser apagada.

Cada chamada aparece imediatamente no terminal, por exemplo `ChatGPT: file_write /caminho/arquivo iniciando`, seguida de sucesso ou erro e um resumo. O servidor não escreve em log o Bearer Token nem o conteúdo dos arquivos. O conteúdo lido ainda é devolvido ao ChatGPT como resultado da ferramenta.

## Tunelamento

Para uso fixo, configure uma vez o túnel Cloudflare nomeado para o hostname `mcp.tavunox.shop` e origem `http://127.0.0.1:3000`. Em seguida, o comando de atualização acima inicia o serviço e o túnel com validação de autenticação.

O túnel Quick temporário continua disponível para testes:

```sh
python start.py --tunnel --port 3000
```

## Testes

```sh
python -m unittest -v
```
