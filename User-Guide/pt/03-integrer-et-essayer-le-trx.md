# 3. Integrar o TRX e testá-lo

> **Segurança.** Durante toda esta parte: **carga fantasma** no conector de antena, **potência reduzida**
> (10 W, por exemplo), ninguém perto da antena desconectada.

## 3.1 O assistente de configuração (menu 2.1)

O transceptor é consultado **somente para leitura**: nenhuma transmissão durante o assistente. Nada é salvo se você
desistir no meio do caminho.
Os valores próprios do seu transceptor estão na ficha dele:

| Pergunta | Resposta |
|---|---|
| Modelo do transceptor | digite o nome (`ic-7300`, `ftdx10`…) e escolha na lista (número Hamlib na ficha: IC-7300MK2 = 3094, FTDX10 = 1042). Para alguns transceptores, o assistente lembra os menus a verificar (parte 1) |
| Porta serial do CAT | a porta de **controle** (Debian e Raspberry Pi: oferecida automaticamente; Windows: a COM anotada na parte 1) |
| Velocidade | **idêntica** à velocidade CAT ajustada no transceptor |
| Método de PTT | **CAT** (oferecido) |
| A voz sai pela USB? | **sim**, se o transceptor modula pela USB em fonia (parte 1); senão, a transmissão ficará limitada aos modos digitais |
| Placas de som (recepção, transmissão) | a do **transceptor** para as duas (o nome dela está na ficha) |
| Espectro HF por uma segunda porta | a **segunda porta** do transceptor, se ele tiver uma (Icom IC-7300MK2…); senão, **nenhuma** |
| Bandas permitidas para transmissão | as bandas da **sua licença**, somente. Lista vazia = somente recepção |
| Acesso de rede | “**Local network or VPN, over HTTPS with a certificate generated here**” (rede local ou VPN, em HTTPS com um certificado gerado aqui) (recomendado) |
| Contas | um usuário (letras, números, `_`, `-`) e uma **senha longa** (Enter = uma senha forte é gerada: anote-a); Enter com o usuário vazio para terminar |
| Potência máxima do transceptor | a do seu transceptor (muitas vezes **100** watts) |
| Duração máxima de uma transmissão (TOT) | **90** segundos (valor padrão, limite máximo 120) |
| Retransmissão de gravações | **não** (resposta padrão) |

No final, o assistente mostra o endereço a abrir (`https://<endereco-da-estacao>:8443`) e a **impressão digital do
certificado** (útil para o aplicativo Android, parte 4).

## 3.2 O diagnóstico (menu 6.1)

Ele verifica tudo sem alterar nada: cada linha está **OK**, a **acompanhar** ou com **falha**, com o que fazer.
Corrija cada falha antes de seguir em frente (menu 8.1 para um ajuste, ou execute o assistente de novo).

Falhas comuns nesta etapa: porta errada (a segunda porta do transceptor em vez da de controle; Yaesu: Standard em vez
de Enhanced), velocidade do transceptor diferente da informada no assistente, placa de som do transceptor tomada pela
área de trabalho (parte 1.4); em um Raspberry Pi, uma fonte fraca demais (“subtensão”, “undervoltage”, parte 2).

## 3.3 O teste guiado do transceptor (menu 2.2)

A estação fica parada durante o teste.

1. **Opção 1, somente recepção**: enlace CAT, áudio recebido, mudança de frequência e de modo, larguras de filtro.
   Ouça se o áudio recebido está limpo e em um nível correto (senão: ajuste do transceptor indicado pela ficha dele, depois ganho do áudio recebido no menu 2.9).
2. **Opção 2, recepção e depois transmissão**: carga fantasma, potência reduzida. Cada passagem para transmissão pede
   que você digite `TRANSMIT` (ou `EMETTRE`).

Copie o **resumo final** mostrado na tela: ele serve para o relatório de validação.

## 3.4 Iniciar a estação e ajustar a modulação

1. Menu **1.1**: a estação inicia (o transceptor sempre volta para recepção ao iniciar). Faça um diagnóstico de novo
   (menu 6.1) alguns segundos depois.
2. Abra a página `https://<endereco-da-estacao>:8443` em um celular ou um PC da rede (detalhes e aviso do
   certificado: parte 4) e entre com sua conta.
3. Banda permitida, carga fantasma, modo de fonia que seu transceptor modula pela USB (USB ou LSB; em um Icom, USB-D
   ou LSB-D, parte 1): toque no **PTT** (alternância: um toque para transmitir, um toque para voltar à recepção),
   fale normalmente por alguns segundos, toque de novo.
4. Observe o **ALC** na página: ele deve se mexer nos picos de voz sem ficar no máximo. Ajuste o nível de entrada USB
   do transceptor até obter esse resultado (Icom: **USB MOD Level**; Yaesu: **RPORT GAIN** no menu do modo usado; o
   nome exato está na ficha do transceptor).

## 3.5 Os testes de segurança

Faça **todos**, com carga fantasma, antes de qualquer transmissão em uma antena. Cada um deve terminar com o
transceptor de volta à recepção (verifique na tela do transceptor, não só na página).

| # | Teste | Resultado esperado |
|---|---|---|
| 1 | Durante uma transmissão, botão **STOP** da página | volta imediata à recepção |
| 2 | Transmitir sem tocar em nada | contagem regressiva e bipe 10 s antes do fim, volta à recepção após **90 s** |
| 3 | Durante uma transmissão, desligar o Wi-Fi do celular (ou fechar a aba) | volta à recepção em cerca de **2 s** |
| 4 | Durante uma transmissão a partir do celular, bloquear a tela | volta à recepção |
| 5 | Ajustar uma frequência fora das suas bandas permitidas, tocar no PTT | transmissão **recusada**, mensagem na página |
| 6 | Transmitir **pelo microfone do transceptor** (sem a estação) | a página mostra o operador local e bloqueia o PTT remoto durante a transmissão e por mais 2 minutos |
| 7 | Durante uma transmissão, tecla **STOP TX** do painel (menu 1.3) | volta à recepção |
| 8 | Durante uma transmissão, parar a estação (menu 1.2) | volta à recepção |
| 9 | Reiniciar o PC (ou o Pi) com o transceptor ligado | o transceptor **nunca** entra em transmissão durante a inicialização |

Um teste que não dá o resultado esperado: **não use a estação para transmitir**, pare-a (menu 1.2) e peça ajuda
(parte 8) com o relatório do menu 6.3.

## 3.6 Para ir mais longe (opcional)

- **Qualificação do transceptor** (menu 8.3, `trx-qualif`): para um especialista que quer verificar tudo o que o
  Hamlib declara para o seu transceptor. Comece pela opção 2 (exploração sem transmissão); o relatório produzido é
  valioso para validar a ficha do transceptor. A opção 6 (“valise de qualificação”) encadeia tudo para um membro da
  equipe que veio qualificar o transceptor: leitura do transceptor antes e depois (o que deve ser restaurado à mão),
  exploração, qualificação, os testes de segurança do § 3.5 cronometrados e um relatório zip a entregar aos
  desenvolvedores.
- **Perfil do transceptor** (menu 2.3): salva a configuração com um nome (“IC-7300 casa”) para carregá-la mais
  tarde se você trocar de transceptor.

## 3.7 Relatar a validação

Se o seu transceptor ainda não foi validado (lista: https://bob56fr.github.io/openRemoteTRX/postes/), o seu resultado
conta: abra um chamado “Report a bug” (relatar um problema) (mesmo que tudo esteja bem, título “<seu transceptor>:
testes de colocação em serviço”) com o resumo do teste guiado, o resultado dos 9 testes de segurança e, se ele tiver
uma ficha, os pontos que ela pede para verificar.
