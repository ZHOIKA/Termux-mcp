# Termux MCP

Conecte o ChatGPT ao seu Android pelo Termux. Você pode consultar bateria, armazenamento e versão do sistema via ADB. Use /MCP para gerenciar arquivos sem root. O servidor oferece 18 ferramentas, incluindo lista e abertura de apps e cópia de APKs e não aceita comandos livres de shell.

**Já instalou?** Encerre o túnel anterior com Ctrl+C e execute no Termux.

```sh
cd ~/Termux-mcp && git pull --ff-only && python tunnel.py
```

O programa reutiliza o perfil e a chave salvos. O comando antigo `python start_openai_tunnel.py` faz o mesmo. Para o modo HTTP, consulte o [guia de Cloudflare e OAuth](docs/cloudflare.md).

## 1. Prepare o celular

Instale o [Termux](https://github.com/termux/termux-app#installation). Abra o app e rode os comandos abaixo na pasta pessoal. A primeira compilação baixa dependências e pode levar alguns minutos.

```sh
pkg update
pkg install git python golang clang android-tools curl
cd ~
git clone https://github.com/ZHOIKA/Termux-mcp.git
cd Termux-mcp
```

Se a pasta já existe, use o comando de atualização no topo. Mantenha o projeto nessa pasta, pois o perfil registra o caminho do servidor. Use uma conta com acesso ao repositório se o GitHub pedir autenticação.

## 2. Prepare o túnel OpenAI

1. Abra [Tunnels](https://platform.openai.com/settings/organization/tunnels) e confira a organização e o espaço de trabalho do ChatGPT. Crie um túnel ou selecione um existente. Guarde o ID que começa com `tunnel_`.
2. Em [API keys](https://platform.openai.com/settings/organization/api-keys), crie uma chave de execução restrita com **Tunnels Read + Use**. Criar túneis exige **Read + Manage**. Não use uma chave de administrador no celular.
3. Se a opção de túnel estiver indisponível, confirme o acesso com o administrador do espaço. Consulte o [guia oficial](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).

## 3. Inicie pela primeira vez

```sh
python tunnel.py
```

O modo padrão resume a saída. Para acompanhar as quatro etapas e os logs completos, use `python tunnel.py --verbose`. Evite compartilhar os logs, pois podem conter identificadores e caminhos locais.

| Etapa | O que acontece |
| --- | --- |
| 1/4 | Procura o cliente em `~/.local/bin` e no PATH. Se necessário, compila a versão v0.0.12 no Termux. |
| 2/4 | Pede o ID se faltar o perfil e a chave se ainda não estiver salva. Cole a chave e pressione Enter. Nada aparece enquanto você digita. |
| 3/4 | Executa `doctor`. Se o comando falhar, a chave anterior é mantida. |
| 4/4 | Inicia o cliente. Mantenha a sessão aberta durante a configuração e o uso. |

O início da etapa 4 ainda não confirma a conexão. Abra uma **segunda sessão** do Termux e teste o endereço local padrão do cliente.

```sh
curl -i http://127.0.0.1:8080/readyz
```

Espere HTTP 200 e `ready`. Isso verifica o cliente local. O teste do ChatGPT vem a seguir.

## 4. Conecte ao ChatGPT

1. Abra [Configurações de conectores](https://chatgpt.com/#settings/Connectors) e procure a criação de um app ou plugin MCP privado.
2. Dê o nome **Termux**, escolha **Tunnel** como conexão e selecione o mesmo túnel da etapa 2. O adaptador stdio não usa o OAuth do Cloudflare. Nunca cole a SK no chat.
3. Salve, habilite o conector e envie **“@Termux liste os dispositivos ADB”**.
4. Se aparecer `List of devices attached`, o servidor respondeu. Uma lista vazia indica que o ADB ainda não tem um aparelho conectado.

## 5. Teste o Android

Na segunda sessão, execute `adb devices -l`. Se o aparelho já aparece com estado `device`, peça **“@Termux como está a bateria?”**. Se a lista estiver vazia e o Android oferecer depuração sem fio, use uma rede confiável e siga o [guia de pareamento ADB](https://developer.android.com/tools/adb#wireless-android11-command-line).

Ative a depuração sem fio nas opções do desenvolvedor. Escolha o pareamento por código. Substitua os exemplos abaixo pelos endereços exibidos no celular. A porta de conexão fica na tela principal de depuração sem fio e pode ser diferente da porta de pareamento.

```sh
adb pair IP:PORTA_DE_PAREAMENTO
adb connect IP:PORTA_DE_CONEXAO
adb devices -l
```

Digite o código somente no Termux quando solicitado. Desative a depuração quando terminar. O pareamento no próprio celular depende do Android e do fabricante.

## Uso diário

Execute na pasta `~/Termux-mcp`.

| Ação | Comando |
| --- | --- |
| Logs completos | `python tunnel.py --verbose` |
| Iniciar | `python tunnel.py` |
| Verificar sem manter o túnel aberto | `python tunnel.py --diagnostico` |
| Substituir a chave e iniciar | `python tunnel.py --trocar-chave` |
| Desativar as cores do inicializador | `NO_COLOR=1 python tunnel.py` |
| Ver opções | `python tunnel.py --help` |
| Encerrar | Ctrl+C na sessão do túnel |

O diagnóstico exibe a saída detalhada e também instala o cliente e configura o perfil se faltarem. As cores aparecem em terminais compatíveis. O cliente oficial controla a própria saída.

### Dados locais e troca de túnel

Em `~/.config/tunnel-client/`, o arquivo `termux-mcp.yaml` guarda o perfil e `termux-mcp.key` guarda a chave **em texto simples**, com permissão 600. Processos com o mesmo usuário ou root podem acessá-la. Não compartilhe esses arquivos, logs privados ou capturas com credenciais. Em caso de exposição, revogue a chave no painel e gere outra.

Para trocar de túnel ou corrigir o caminho depois de mover o projeto, encerre o processo e renomeie o perfil. Use outro nome se o backup já existir.

```sh
mv -i ~/.config/tunnel-client/termux-mcp.yaml ~/.config/tunnel-client/termux-mcp.yaml.bak
python tunnel.py
```

Informe o novo ID e atualize a seleção no ChatGPT. Se mudou de organização, use também `--trocar-chave`.

## Apps instalados\n\nUse `app_list` para listar os apps, `app_launch` com o pacote Android para abrir um app e `app_export_apk` para copiar o APK base para `/MCP/<pacote>.apk`.\n\n## Recados no terminal

Com o túnel aberto, peça **@Termux mostre “Oi, Davi!” no terminal**. A ferramenta `terminal_message` escreve até 240 caracteres em uma linha com o prefixo `[ChatGPT]`. O inicializador confirma a impressão por uma fila temporária privada. Recados não executam comandos. Depois de atualizar, reinicie o túnel e atualize as ferramentas do conector.

As demais operações exibem uma linha de atividade. O conteúdo de arquivos não aparece no terminal. Para ler o arquivo do exemplo na própria tela, use `cat ~/MCP/oi.txt`.

## Arquivos sem root

O caminho virtual `/MCP` corresponde a `~/MCP` no Termux. A primeira operação cria a pasta. Use o prefixo em todos os caminhos, inclusive ao mover arquivos. Links simbólicos são recusados. Fora dessa área, as operações antigas continuam exigindo root. A edição por trecho só funciona em /MCP.

Após atualizar e reiniciar, atualize a lista de ferramentas do conector para reconhecer `file_edit`. Experimente estes pedidos em sequência.

1. Crie /MCP/oi.txt com o texto “Oi, Davi!”.
2. Troque “Oi” por “Olá” em /MCP/oi.txt e leia o resultado.
3. Renomeie /MCP/oi.txt para /MCP/teste.txt.
4. Apague /MCP/teste.txt.

## Ferramentas disponíveis

| Ferramenta | Entrada e resultado |
| --- | --- |
| `adb_devices` | Lista dispositivos e estados. |
| `android_model`, `android_version` | Consultam modelo e versão. |
| `android_battery`, `android_storage` | Consultam bateria e espaço em /data. |
| `file_list` | `path` de diretório, até 1.000 itens. |
| `file_read` | `path` e opcionalmente `max_bytes`, até 256 KiB. |
| `file_create`, `file_mkdir` | Criam arquivo vazio ou diretório em `path`. |
| `file_write` | `path`, `content` e `confirm_overwrite`. Até 1 MiB. |
| `file_edit` | `path`, `old_text`, `new_text` e `confirm_overwrite=true`. Trecho único em UTF-8, até 256 KiB antes e depois. |
| `file_append` | `path` e `content`. Tamanho final até 1 MiB. |
| `file_move` | `source`, `destination` e `confirm_overwrite`. |
| `file_delete` | `path` e `confirm_delete=true`. Diretório não vazio exige também `recursive=true`. |

As consultas ADB não recebem argumentos. As ferramentas de arquivo usam caminhos absolutos sem segmentos `..`. Leitura e envio de conteúdo aceitam `encoding` igual a `utf-8` ou `base64`. Use `confirm_overwrite=false` para evitar substituir um destino existente.

**Fora de /MCP, atenção ao root.** O helper usa `su` e pode alterar ou excluir arquivos do sistema. Revise cada ação e limite o acesso ao seu conector privado. Se você só quer diagnósticos ADB, mantenha o root negado.

## Solução de problemas

Para diagnosticar uma leitura que aparece vazia no cliente, inicie o túnel com
`TERMUX_MCP_DIAGNOSTICS=1 python tunnel.py`. O servidor e o adaptador registram
no stderr o horário UTC, nome da ferramenta, identificador numérico ou hash do
identificador textual, duração em milissegundos, bytes da resposta e tipo de
erro de serialização. Caminhos, argumentos, conteúdo de arquivos e credenciais
não entram nesses registros. Sem a variável, esses registros ficam desligados.
`--diagnostico` verifica a configuração do cliente e encerra; ele não ativa os
registros das chamadas MCP.

`file_read` fornece o mesmo objeto em `structuredContent` e em `content` como
JSON textual para clientes antigos. Seu `outputSchema` descreve o objeto de
sucesso; respostas de erro continuam com `isError=true` e texto explicativo.

| Sintoma | Próximo passo |
| --- | --- |
| Falha na compilação | Confira `go version`, `clang --version`, espaço livre e conexão com GitHub. Repita a instalação dos pacotes da etapa 1. |
| ID inválido | Copie o ID completo do painel, sem a URL. |
| Falha de autenticação | Confira organização e permissões. Rode `python tunnel.py --trocar-chave` com uma chave válida. |
| Conector carregando | Confira o teste local, mantenha a sessão aberta e verifique se o ChatGPT selecionou o mesmo túnel. |
| Porta ocupada | Encerre a sessão antiga antes de iniciar outra. |
| `ADB_ERROR` | Confira se há exatamente um dispositivo conectado e autorizado em `adb devices -l`. |
| `ROOT_DENIED` | O helper não conseguiu usar root. Os diagnósticos ADB continuam disponíveis se houver aparelho conectado. |

## Desenvolvimento

`tunnel.py` chama `start_openai_tunnel.py`. O cliente abre `tunnel_stdio.py`, que encaminha JSON-RPC para `server.py`. Os logs vão para stderr. `terminal_ui.py` controla as cores. `root_file_helper.py` implementa as operações de arquivo. O modo HTTP usa `start.py` e `oauth.py`.

Execute `python -m unittest -v` com Python 3.11 ou mais recente. Os testes de inicialização simulam o cliente. Para validar no aparelho, repita as etapas 3 a 5.
