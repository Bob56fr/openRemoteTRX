# 10. Resumo: em que ponto você está?

Marque conforme avança. Na página web do guia, as caixas são marcadas on-line e continuam marcadas no seu
navegador; no GitHub, imprima esta página ou copie a lista.

## 0. Antes de começar

- [ ] Condições da operação remota verificadas para a minha licença
- [ ] Carga fantasma disponível para os testes
- [ ] Sistema escolhido (Debian recomendado, Raspberry Pi ou Windows) e pacote baixado

## 1. Preparar o transceptor

- [ ] Driver USB do fabricante instalado antes de conectar o cabo (Windows)
- [ ] Porta de controle do transceptor identificada (ficha do transceptor)
- [ ] Velocidade CAT do transceptor anotada, menus da ficha do transceptor ajustados
- [ ] Voz pela USB ajustada em cada modo usado
- [ ] Nenhuma linha RTS / DTR da porta USB aciona a transmissão
- [ ] VOX desligado, temporizador de transmissão do transceptor em 3 min, potência máxima ajustada
- [ ] Placa de som do transceptor removida do áudio padrão do PC

## 2. Instalar a estação

- [ ] Software instalado (install.sh ou installer.cmd)
- [ ] Sessão reaberta (Debian, Raspberry Pi); perfil de rede Privado e suspensão desativada (Windows)
- [ ] Raspberry Pi: fonte oficial, ventilador, `throttled=0x0`

## 3. Integrar o TRX e testá-lo

- [ ] Assistente concluído (modelo do meu transceptor, porta de controle, PTT por CAT, bandas da minha licença)
- [ ] Diagnóstico sem falha
- [ ] Teste guiado somente em recepção bem-sucedido
- [ ] Teste guiado com transmissão bem-sucedido em carga fantasma
- [ ] Estação iniciada, página aberta, modulação ajustada com o ALC (nível de entrada USB do transceptor)
- [ ] Teste 1: STOP corta a transmissão
- [ ] Teste 2: corte após 90 s, aviso 10 s antes
- [ ] Teste 3: enlace cortado durante a transmissão, volta à recepção
- [ ] Teste 4: tela bloqueada durante a transmissão, volta à recepção
- [ ] Teste 5: transmissão recusada fora das minhas bandas
- [ ] Teste 6: transmissão pelo microfone do transceptor, PTT remoto bloqueado
- [ ] Teste 7: STOP TX do painel
- [ ] Teste 8: estação parada durante a transmissão
- [ ] Teste 9: nenhuma entrada em transmissão quando o PC (ou o Pi) liga
- [ ] Resultado dos testes relatado, se o meu transceptor ainda não foi validado (chamado “<meu transceptor>: testes de colocação em serviço”)

## 4. Usar na rede local

- [ ] Endereço IP reservado para o PC da estação no roteador
- [ ] Página web aberta em https, certificado aceito, microfone permitido
- [ ] Uma conta por dispositivo (menu 4.3), senhas longas
- [ ] Aplicativo Android pareado pelo QR code (menu 4.1), teste de transmissão e STOP

## 5. Usar a distância

- [ ] Escolha feita: VPN (recomendado) ou porta aberta
- [ ] Um perfil VPN por dispositivo
- [ ] Pelo 4G: página, áudio recebido, transmissão em carga fantasma, STOP
- [ ] Pelo 4G: modo avião durante a transmissão, volta à recepção

## 6. Estação sem supervisão

- [ ] Alertas ntfy recebidos (tópico longo e secreto), mensagem “Estação em serviço” vista
- [ ] PC ajustado para ligar de novo após uma queda de energia (um Pi faz isso sozinho)
- [ ] Nobreak, protetor contra surtos, ventilação do transceptor
- [ ] Sei reativar a estação em bloqueio de segurança (menu 1.4) depois de encontrar a causa

## 7. Operação no dia a dia

- [ ] Sei iniciar, parar e monitorar a estação
- [ ] Sei atualizar e voltar à versão anterior
- [ ] Configuração e certificado salvos em outro lugar
- [ ] Perfil do transceptor salvo (menu 2.3)

## Estação em serviço

- [ ] Primeira transmissão na antena, nas minhas bandas, com identificação
