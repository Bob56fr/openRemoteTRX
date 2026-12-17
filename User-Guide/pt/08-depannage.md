# 8. Solução de problemas

## 8.1 O primeiro reflexo

1. **Diagnóstico** (menu 6.1): ele diz o que está errado e o que fazer.
2. **Registro** (menu 6.2): as mensagens começam com um código “ORT-NNNN”.
3. Cada código tem sua página de explicação (causa, o que fazer): https://bob56fr.github.io/openRemoteTRX/erreurs/
   (campo de busca: digite o código).
4. **Solução de problemas interativa** (por enquanto em inglês): https://bob56fr.github.io/openRemoteTRX/depanneur/en/ : uma
   pergunta por vez (conexão, áudio, transmissão recusada), até o que fazer e o menu a abrir.
   No console web, o link “Solução de problemas”, no alto à esquerda, abre a página já preenchida para a sua estação.

## 8.2 Problemas frequentes

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| O diagnóstico não encontra o transceptor | transceptor desligado; porta errada (a segunda porta do transceptor, ou “Standard” nos Yaesu); velocidade do transceptor diferente da informada no assistente; driver ausente (Windows) | ligar; refazer o menu 2.5 com a porta de controle; ajustar a velocidade (ficha do transceptor) |
| Nenhum áudio recebido | placa de som do transceptor tomada pela área de trabalho; microfone proibido para os aplicativos (Windows); nível baixo demais (ajuste do transceptor, ganho do menu 2.9) | parte 1.4; parte 2, aba Windows; ficha do transceptor |
| A transmissão sai, mas nada é modulado | nesse modo, o transceptor pega a voz do próprio microfone, não da USB (Icom: DATA MOD; Yaesu: MOD SOURCE e REAR SELECT) | ficha do transceptor, “Voz pela USB” |
| Transmissão recusada “microfone do transceptor aberto” (ORT-5119) | nesse modo, a fonte de modulação do transceptor é o próprio microfone (Icom: DATA MOD em MIC ou MIC,USB) | colocar DATA MOD em USB no transceptor (ficha do transceptor, “Voz pela USB”); menu 2.11 do console |
| Só os modos DATA conseguem transmitir | o assistente anotou que a voz não passa pela USB | ajustar o transceptor, depois executar o assistente de novo e responder “sim” |
| ALC no máximo, áudio saturado | nível de entrada USB do transceptor alto demais (Icom: USB MOD Level; Yaesu: RPORT GAIN) | parte 3.4 |
| O transceptor entra em transmissão quando o PC liga | uma linha RTS ou DTR da porta USB aciona a transmissão (Icom: USB SEND / USB Keying; Yaesu: RPTT SELECT, PC KEYING) | **desconecte a USB**, coloque esses ajustes em OFF (ficha do transceptor) |
| Raspberry Pi lento, áudio picotado, USB do transceptor que cai | fonte fraca demais ou superaquecimento (`vcgencmd get_throttled` diferente de `throttled=0x0`) | fonte oficial, ventilador (parte 2, aba Raspberry Pi) |
| “Microfone indisponível” na página | página aberta em HTTP | abrir o endereço com **https://** |
| Página inacessível pelo celular | estação parada; endereço mudou; rede no perfil Público (Windows) | menu 1.1; parte 4.1; parte 2, aba Windows |
| Conectado, mas sem áudio a distância | o UDP não passa (porta aberta no roteador) | VPN (parte 5) |
| Quedas a cada 15 a 30 s | dois dispositivos no mesmo perfil VPN | um perfil por dispositivo |
| Transmissão cortada sozinha | duração máxima atingida, celular que não responde mais, frequência fora das bandas, operador local | normal: o motivo aparece na página e no registro |
| Nada mais responde, alerta “estação em bloqueio de segurança” | falhas repetidas | parte 6.2 |
| Teste do transceptor recusado: “ORT-9313 … the station is running” (a estação está em funcionamento) | o teste precisa do transceptor só para ele | parar a estação (menu 1.2), refazer o teste, reiniciar a estação |
| Uma ferramenta para com “ORT-9312 … unexpected error” (erro inesperado) | defeito do software em um caso não previsto (transceptor novo, placa de som…) | a mensagem indica o arquivo de detalhes (pasta `plantages`): anexe-o ao pedido de ajuda (parte 8.3) |

## 8.3 Pedir ajuda

1. Menu **6.3**: cria um relatório de diagnóstico (zip na Área de Trabalho, ou na pasta da conta em um Pi sem área de trabalho) **sem nenhuma senha** (tanto no Windows quanto no Debian). No console web, o botão
   **“Download the report”** (baixar o relatório) traz o relatório direto para o seu PC ou celular. Os rastros das ferramentas que pararam em um erro
   (código ORT-9312) ficam na pasta `plantages` da pasta de estado da estação, e o relatório os inclui.
   Para lê-lo você mesmo: menu **6.6**, que dá o link do **analisador**; deposite o zip lá e a análise é
   feita no seu navegador (o relatório não é enviado a lugar nenhum).
2. Pela página web: seção “Relatar um problema” (texto revisado antes do envio).
3. Abra um chamado em https://github.com/Bob56fr/openRemoteTRX/issues com o formulário em **inglês**
   (“Report a bug”), descreva o que você estava fazendo, o que esperava, o que aconteceu, e anexe o relatório.
4. **Receber ajuda a distância** (monitoramento entre estações, menu **6.5**, a ativar primeiro: parte 9): a pessoa que
   ajuda você cria um código de 10 caracteres e dita para você; escolha “estou sendo ajudado” na entrada do menu, digite o código na opção 2, depois comparem em voz alta os **6
   dígitos** mostrados dos dois lados. Diferentes: responda “no” (não), o enlace é apagado. Depois, escolha o que você
   envia (“Diagnostic” recomendado; frequência e modo só se quiser). A pessoa vê então o estado da sua estação
   e os códigos de erro dela, **mascarados** (nem senha, nem endereço, nem número de série), e pode **pedir** a você o modo
   assistência (notícias a cada 30 segundos, por um tempo limitado): é você quem aceita (opção 4). Ela não
   pode **comandar nada** na sua estação. Você para tudo quando quiser (opção 7). Ela também pode
   pedir o seu **relatório de diagnóstico** (o do ponto 1, totalmente mascarado); você também pode enviá-lo
   por conta própria (opção 5); ela acompanha o andamento no console dela (pedido, aceito, recebido). Do lado dela, ela recebe um alerta no celular se a sua estação parar de dar
   notícias. **Longe da sua estação**, tudo também pode ser feito na página web, seção “Monitoramento”: botão
   “Receber ajuda: tenho um código”, comparação dos 6 dígitos, escolha do que é enviado, resposta aos pedidos, fim.
5. **Mostrar sua tela para a pessoa que ajuda você** (tela compartilhada, menu **6.7**, nada a ativar, funciona mesmo antes
   de a estação estar configurada): no console de texto (terminal ou SSH, Debian ou Raspberry Pi), opção 1. O
   console mostra um código de 10 caracteres: dite-o, depois pressione Enter. A pessoa que ajuda você abre o menu
   6.7, opção 2 (no PC dela, inclusive Windows) e digita o código: ela vê o seu console ao vivo, criptografado de ponta a ponta
   pelo relay de rf-diy.com. Ela não pode **digitar nada**: é você quem digita o que ela disser (por telefone,
   por exemplo). **Ctrl+]** para o compartilhamento (o seu console continua); sair do console para tudo; 2 horas no
   máximo. Também pela linha de comando: `trx-console --partage` (você) e `trx-console --voir CODE` (ela). A janela dela
   deve ser pelo menos do tamanho da sua (o título da janela avisa).
6. **Ver o que a estação diz ao transceptor** (rastreador CAT, página web, contas de **administrador** somente, ajuste
   `[cattrace]`, ativo por padrão): seção “Rastreador CAT”. Cada troca com o transceptor (pelo rigctld)
   aparece com o nome e a função do comando, a resposta, a duração, o receptor (MAIN ou SUB) e o estado dele; as
   visões “Anomalias e mudanças” e “Erros e lentidões” separam o essencial, em toda a memória da estação, e as leituras
   sem mudança são agrupadas; um clique em “… anomalias · … erros” abre essas trocas. O rastreador apenas lê: ele nunca envia nada ao transceptor. Em um erro (comando recusado, transceptor
   mudo, frequência incoerente, corte de segurança), a estação **congela um rastro** (30 s antes, 10 s depois): ele
   aparece em “Rastros congelados” (abrir, baixar) e o relatório de diagnóstico (ponto 1) inclui os 5 mais recentes.
   “Congelar agora” congela um sob demanda.
   O botão **“Painel do transceptor”** desenha os botões do transceptor a partir dessas trocas (ligado, desligado, valor,
   “nunca visto” tracejado, ◆ = mudado no transceptor, colunas MAIN / COMUM / SUB para dois receptores);
   “Destacar (outra tela)” abre o painel em outra janela (permita as janelas pop-up); em um
   rastro congelado, um cursor de tempo mostra o painel a cada instante. Clicar em um botão mostra o detalhe dele, nunca uma ação.
   **“Camada B (bytes, modo diagnóstico)”**: escolha uma duração (1 a 30 min) e depois “Iniciar” para ver também os
   bytes que o rigctld troca com o transceptor, decodificados (visão “Camada B”); ≈ = resposta dada sem consultar o
   transceptor, ⇄ = o Hamlib trocou de VFO para o comando. Para isso, o supervisor reinicia o rigctld (interrupção de 2 a
   3 s, só quando o transceptor está em recepção) e depois o volta ao modo normal no fim do prazo ou em “Parar” (essa interrupção
   aparece como “Reinício previsto”, em cinza: não é um erro);
   as durações medidas ficam então um pouco mais longas. É preciso o Hamlib 5 (senão a página avisa).
