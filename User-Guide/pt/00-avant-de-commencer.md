# 0. Antes de começar

## O que você vai ter

- Seu transceptor controlado de um **navegador** (PC, tablet, celular) ou do **aplicativo Android**: frequência,
  modo, filtros, medidor S, áudio recebido e a **transmissão em fonia** com o microfone do celular ou do PC.
- Uma estação que **se protege sozinha**: ela sempre inicia em recepção, corta a transmissão após uma duração
  máxima (90 s por padrão), se o celular parar de responder ou se o enlace cair, e se recusa a transmitir fora das
  bandas que você declarou.
- Um **supervisor** independente que vigia a estação e pode enviar alertas para o seu celular.

## Como tudo se organiza

![Onde fica cada coisa: os aparelhos, a rede, a estação](images/reseau.svg)

![Os blocos de uma estação openRemoteTRX](images/briques.svg)

- Você usa um **navegador** ou o **aplicativo Android**. Eles conversam com o **gateway**, o coração da estação,
  que roda no **PC da estação**, ao lado do transceptor.
- O gateway comanda o transceptor pelo **rigctld** (o programa do Hamlib) e troca o áudio com a **placa de som do
  transceptor**. É ele que decide a transmissão e aplica as seguranças.
- O **supervisor** vigia tudo de forma independente: ele só pode cortar uma transmissão, reiniciar um serviço e
  enviar **alertas** para você.
- **openRemoteTRX Console**, o painel e o indicador são suas ferramentas no PC: eles leem o estado da estação.
- A configuração cabe em um único arquivo, **`station.toml`**.

Cada termo é explicado no [glossário](glossaire.md).

## O equipamento

| Item | O que é preciso |
|---|---|
| O transceptor | um transceptor conhecido pelo Hamlib, sua fonte de alimentação, uma antena. Os transceptores já testados têm sua ficha: [Icom IC-7300MK2](postes/ic7300mk2.md) (validado), [Yaesu FTDX10](postes/ftdx10.md) (em validação) |
| A ligação PC - transceptor | na maioria dos transceptores recentes, **um cabo USB** que leva ao mesmo tempo o comando (CAT) e o áudio; senão, uma interface externa (Digirig, SignaLink…) |
| O PC da estação | PC com **Debian 12 ou 13** com ambiente gráfico (recomendado), **Raspberry Pi 4 ou 5** com Raspberry Pi OS 64 bits, ou PC **Windows 10/11** 64 bits. Ele fica ligado o tempo todo perto do transceptor |
| A rede | o PC ligado ao roteador, de preferência **por cabo** |
| Para os testes | uma **carga fantasma** (50 Ω) que suporte a potência de teste: **obrigatória** para toda a parte 3 |
| Do lado do usuário | um celular Android 10 ou mais recente, ou qualquer navegador recente |

## Debian, Raspberry Pi ou Windows?

| | Debian (recomendado) | Raspberry Pi | Windows |
|---|---|---|---|
| Hardware | um PC, mesmo antigo (2 núcleos, 4 GB) | Pi 4 (**4 GB** recomendados) ou Pi 5, fonte oficial, refrigeração, de preferência um SSD | um PC 64 bits |
| Sistema | Debian 12 ou 13 | Raspberry Pi OS 64 bits (Debian 12 ou 13), com ou sem ambiente gráfico | Windows 10 ou 11 |
| Pacote | `trx-remote-debian-X.Y.Z.zip` | o **mesmo** do Debian | `trx-remote-windows-X.Y.Z.zip` |
| Inicialização | na inicialização do PC, sem abrir sessão | na inicialização do Pi, sem abrir sessão | ao **abrir a sua sessão** (o PC deve ficar com a sua sessão aberta, bloqueada se você quiser) |
| Atualizações | pela Internet a partir do openRemoteTRX Console, assinatura verificada | como no Debian | manualmente, executando o instalador de uma nova versão |
| Ferramentas | openRemoteTRX Console (menus 1 a 8) | o mesmo, na área de trabalho do Pi ou por SSH a partir de outro PC | openRemoteTRX Console também, pelo único atalho menu Iniciar > openRemoteTRX (exceto as atualizações, menus 7.x) |
| Situação | validado (IC-7300MK2) | em uso por um beta tester; carga (SDR, FreeDV, vários visitantes) ainda não medida | validado (IC-7300MK2) |

O Raspberry Pi 3 e os modelos mais antigos são lentos demais para o áudio ao vivo: a instalação avisa.

## Regulamentação

> **Segurança e responsabilidade.** Você continua responsável por cada transmissão da sua estação, **inclusive a
> distância**: respeito à sua licença, às bandas e às potências permitidas, identificação. As condições da operação
> remota dependem do país: informe-se junto à sua administração (no Brasil: a Anatel; na França: a ANFR) antes de usá-la.
> Alguns botões de banda da página (85, 45, 11 m) servem apenas para **escuta**: não são bandas de
> radioamador.

## Onde encontrar o software

Os pacotes de instalação estão na página de versões do projeto:
https://github.com/Bob56fr/openRemoteTRX/releases

- Debian e Raspberry Pi: `trx-remote-debian-X.Y.Z.zip` (e seu arquivo de assinatura `.sig`).
- Windows: `trx-remote-windows-X.Y.Z.zip`.

O aplicativo Android está em **teste por convite** (Google Play): peça acesso abrindo um ticket (parte 8).
Sem ele, a página web faz tudo a partir do navegador do celular.
