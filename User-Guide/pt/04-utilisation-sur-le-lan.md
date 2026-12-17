# 4. Usar a estação na rede local

A rede local é o Wi-Fi ou o cabo de casa: o celular e a estação estão atrás do mesmo roteador.

Três páginas da estação abrem no navegador, cada uma separada, na sua própria porta do mesmo endereço:

![Três páginas da estação no navegador](images/applis.svg)

## 4.1 Um endereço fixo para a estação

No seu roteador, **reserve um endereço IP** para o PC da estação (reserva DHCP). O certificado criado pelo assistente
leva o endereço do PC: se ele mudar, o navegador e o aplicativo não o reconhecerão mais. Depois de uma mudança de
endereço, execute o assistente de novo (menu 2.1) para refazer o certificado.

O endereço a usar aparece no topo do openRemoteTRX Console e no diagnóstico.

## 4.2 A página web

1. No celular ou em um PC: `https://<endereco-da-estacao>:8443`
2. O navegador informa um **certificado não reconhecido**: é o esperado (certificado criado pela sua estação, não por
   uma autoridade). “Avançado” e depois “Continuar”. Isso só é feito uma vez por aparelho.
3. Entre com a conta criada pelo assistente (Enter no campo da senha basta).

> **Senha lembrada pelo navegador.** O Chrome **nunca** salva uma senha em uma página cujo certificado não é
> reconhecido, mesmo depois de “Continuar”. A solução: instale uma vez, em cada aparelho, a **autoridade da sua
> estação** (abaixo). Depois disso, nenhum aviso e a senha fica lembrada.

### Instalar a autoridade da estação (uma vez por aparelho)

1. Na estação, openRemoteTRX Console, menu **4.4** “Certificado HTTPS da estação”: opção **1** (refazer o certificado,
   assinado pela autoridade da estação), depois reinicie a estação quando o console oferecer. A impressão digital do
   certificado muda: **pareie de novo o aplicativo Android** (menu 4.1).
2. No aparelho, abra a página da estação: abaixo da senha, toque em **“Instalar o certificado da estação”** (ou abra
   `https://<endereco-da-estacao>:8443/station-ca.crt`).
3. **Windows**: abra o arquivo baixado, “Instalar Certificado”, “Usuário Atual”, “Colocar todos os certificados no
   repositório a seguir”, **“Autoridades de Certificação Raiz Confiáveis”**, Concluir, depois aceite o aviso do
   Windows. Feche **todas** as janelas do Chrome e abra-o de novo.
   Atenção: com “Selecionar automaticamente o repositório de certificados”, o Windows o coloca em “Pessoal”, onde o
   Chrome o ignora (endereço ainda riscado em vermelho): instale de novo escolhendo o repositório certo.
4. **Android**: Configurações, Segurança (ou “Segurança e privacidade”), Mais configurações de segurança,
   Instalar do armazenamento (ou “Criptografia e credenciais”), **“Certificado CA”**, escolha o arquivo
   baixado e confirme. Abra o Chrome de novo.
5. Abra a página: nenhum aviso; entre, e o Chrome oferece salvar a senha.

> Essa autoridade só pode garantir endereços privados (rede local, VPN) e os nomes da sua estação, **nada mais**:
> mesmo se a chave dela fosse roubada, não permitiria imitar outro site (banco…) nos seus aparelhos.

O que você deve ver: frequência e modo acompanhando o transceptor, medidor S, áudio recebido (toque no botão de áudio se
o navegador o bloqueou).

Para **transmitir**, a página precisa do **microfone**: o navegador pede na primeira transmissão. Ele só o
oferece em HTTPS, daí o certificado.

> **Segurança.** O PTT é **alternado (toggle)**: um toque para transmitir, um toque para voltar à recepção. O estado
> exibido é o que a estação confirma, nunca uma suposição. **STOP** corta a qualquer momento. **STOP mantido por
> 3 segundos** (grande contagem regressiva no meio da tela, soltar cancela) abre uma janela: “Desconectar-se” ou “Desligar o TRX a
> distância” (com uma confirmação; somente se o ligamento a distância estiver ativo, menu 2.8). Uma página oculta
> (outra aba, tela bloqueada) para a transmissão.
>
> **Transceptor desligado.** Uma faixa vermelha “RÁDIO DESLIGADO” avisa. Se o ligamento a distância estiver ativo, sua conexão
> liga o transceptor sozinha: uma janela mostra as etapas (portas seriais verificadas, comando, partida, releitura) e,
> em caso de falha, uma mensagem clara com “Tentar de novo” e “Continuar sem o transceptor”; o botão “Ligar o transceptor”
> da faixa faz a mesma coisa. Uma reconexão automática nunca liga o transceptor. O aplicativo faz o mesmo
> (o STOP dele corta assim que é tocado); no carro, o Android Auto mostra “RÁDIO DESLIGADO” ou “LIGANDO O RÁDIO…” no título.

### A tela de conexão

Depois da imagem de abertura, a página mostra a tela **“Conexão à estação”**: usuário, senha,
**Modelo de página** e idioma. Antes mesmo da senha, três indicadores dizem se a **estação** está acessível, a
**versão** dela e se o **transceptor** está ligado, desligado ou em estado desconhecido (a estação pode não informar: ajuste
`[network] public_status` do `station.toml`, ativo por padrão; ele não revela mais nada). **“Microfone e
som…”** abre os ajustes do microfone, do áudio e do enlace; **“Voltar à conexão”** volta para a tela.

### Duas apresentações: modelo A e modelo B

- **Modelo A**: a página clássica, para celular, tablet e janelas pequenas.
- **Modelo B**: a apresentação **tela grande em paisagem** de um computador (pelo menos 1400 × 860 pontos). À esquerda,
  a coluna de sempre, organizada em dois grupos com título, **Recepção** e **Transmissão** (PTT, STOP, o **cadeado**
  “Transmissão permitida”, EQ e **Roger beep** no grupo Transmissão); no centro, o **espectro do transceptor** em cima e
  uma **tela com abas** embaixo (SDR, ROE, Log, Cluster, Áudio TX, Gravações, Difusão, FreeDV, SELCALL:
  somente as funções oferecidas pela sua estação); à direita, abas **Memórias**, **Amigos**, **Monitoramento** e
  **SDR** (ajustes do SDR, presente quando a aba SDR do centro está exibida); em cima, **Abrir o console**,
  **Configurações** e **Zoom**; embaixo, uma barra de estado (enlace, rede, máquina, versão, hora UTC). Um ponto
  vermelho em uma aba indica uma ferramenta que pode transmitir. Acima de 2200 pontos de largura, duas abas aparecem
  lado a lado.

No modelo B:

- a **barra entre o espectro e as abas** pode ser arrastada com o mouse (ou setas para cima / para baixo) para dividir a
  altura; um clique duplo restaura a divisão original; ela fica lembrada pelo aparelho;
- **Zoom** amplia ou reduz a página inteira (de 50 a 200 %), como o zoom do navegador;
- o ícone **⛶** à direita do zoom coloca o navegador em **tela cheia** (novo toque ou Esc para sair); para ter uma janela sem barra de endereço, abas nem favoritos sem estar em tela cheia, abra a página como um aplicativo: Chrome, menu ⋮ → “Transmitir, salvar e compartilhar” → “Criar atalho…” marcando “Abrir como janela” (ou “Instalar página como app”); Edge, menu … → “Aplicativos” → “Instalar este site como um aplicativo”;
- o **cadeado** substitui a caixa “Transmissão permitida”: fechado e vermelho, a página não transmite; aberto e verde,
  a transmissão é permitida (mesma regra de antes);
- **Roger beep** liga ou desliga o roger beep da estação (o mesmo ajuste da seção dos bipes);
- **⧉** ao lado das abas **SDR**, **Cluster** e **Log**: o SDR (waterfall e ajustes), o Cluster ou o Log vão para uma **janela separada** do
  navegador (tela grande, segunda tela); na página, a aba vira “SDR ⧉” ou “Cluster ⧉” (tocar nela mostra a janela) e
  **↩** a recoloca na página; fechar essa janela, ou a página, também a recoloca. Tamanho e posição ficam lembrados pelo aparelho. Se
  nada abrir, permita as janelas pop-up para a página da estação. Nada do que transmite é destacado;
- controles deslizantes **Volume** e **SQL** lado a lado (grupo Recepção): Volume = volume geral da página, áudio do TRX e do SDR juntos, lembrado pelo aparelho; na seção **SDR**, **NB** vem depois de **FIL** e **Ouvir o SDR** ganha um contorno amarelo durante a escuta; o teclado de digitação das frequências abre no centro da janela;
- **Configurações**: as seções são abas, organizadas por grupo (Áudio, Funções, Exibição, Estação, Diagnóstico);
  só uma seção aparece por vez. **Qualidade da rede** e **Rastreador CAT** têm um **⧉** que as abre em uma janela grande
  separada (mesmo funcionamento descrito acima);
- nos ajustes do **SDR**, a frequência ouvida e o centro do waterfall aparecem como a do transceptor:
  um **toque** (ou um clique) abre o teclado de digitação; os modos são botões, **FIL** passa para o filtro seguinte, e  **Vista** (largura exibida: 2 MHz, 1 MHz, 500, 250, 125, 62,5, 31 kHz, para ver os detalhes de uma estação; quanto mais estreita a vista, mais fino o detalhe: até 8 Hz por ponto em 31 kHz, exibido depois da largura), **Largura**,
  **Antena** e **linhas/s** passam para o valor seguinte a cada toque;
- o **sinal de teste** (dois tons, portadora) fica na aba **Difusão**;
- para se desconectar: **toque longo no STOP** (o botão Desconectar continua em Configurações, seção Áudio).

A escolha é feita em **Modelo de página** (tela de conexão, ou Configurações, seção Exibição): **Automático**
(B em uma tela grande de computador, A nos outros casos), **Modelo A** ou **Modelo B**. Ela fica lembrada pelo aparelho. A
mudança nunca acontece durante uma transmissão: ela espera a volta à recepção. Se você criou o seu próprio
layout com o designer, ele prevalece e a página fica no modelo A.

**Funções exibidas neste aparelho** (Configurações, seção Exibição): desmarque uma função opcional para
ocultá-la (a aba dela desaparece); **“Mostrar tudo”** as traz de volta. Ocultar não para nada e não muda nada na
estação: uma função em funcionamento continua indicada pelo seu indicador. PTT, STOP e os alertas nunca ficam ocultos.

## 4.3 Vários aparelhos, vários usuários

Regra simples: **uma conta por aparelho**, com o nome do aparelho (`PC`, `S25`, `tablet`…), mesmo que todos sejam
seus. Uma mesma conta aberta em um segundo aparelho **fecha a conexão do primeiro** (e corta a transmissão dele se ele
estivesse transmitindo). Com uma conta por aparelho, a estação sabe qual está transmitindo, e você pode remover um único aparelho (celular
perdido) sem mexer nos outros.

Tudo é feito no menu **4.3 “Operator accounts”** (contas de operadores) do openRemoteTRX Console:

- **adicionar** uma conta: usuário, senha (Enter = uma senha forte é gerada, anote-a), depois o
  **QR code de pareamento** dessa conta para o aplicativo;
- **trocar uma senha** (uma senha esquecida é substituída: a estação não a conhece em claro);
- **desativar** uma conta (celular perdido ou emprestado), depois reativá-la;
- **excluir** uma conta.

A estação aplica as mudanças em poucos segundos, sem reiniciar; a conexão de uma conta desativada,
excluída ou cuja senha mudou é fechada na hora. A última conta de operador ativa não pode ser nem
desativada nem excluída. Só uma pessoa pode transmitir por vez. Para ouvintes sem nenhum comando, prefira
os **visitantes** (menu 4.2, parte 9).

## 4.4 O aplicativo Android

O aplicativo (“openRemoteTRX”, Android 10 ou mais recente) traz o que a página não consegue fazer: transmissão
que continua com a tela apagada, botão de um headset, Android Auto, modo direção.

1. Instale o aplicativo (teste somente por convite, parte 0).
2. Na estação, menu **4.1**: o openRemoteTRX Console mostra o endereço, as contas, a impressão digital do certificado e um
   **QR code** (sem senha).
3. No aplicativo: “**Escanear o QR code da estação**”. O endereço, o usuário e a impressão digital são
   preenchidos; digite a senha.
4. Conecte-se: mesma verificação da página (frequência, áudio recebido), depois um teste de transmissão em carga
   fantasma com STOP.

A impressão digital do certificado protege o enlace: o aplicativo recusa uma estação cujo certificado mudou.
Depois de um novo certificado (mudança de endereço), refaça o pareamento.

> **Segurança.** No carro, o PTT de toque do celular fica oculto (modo direção): use o Android Auto, o
> comando de voz ou os botões do volante, e respeite o código de trânsito.
