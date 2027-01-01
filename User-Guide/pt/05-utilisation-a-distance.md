# 5. Usar a estação a distância (fora da rede local)

A estação não gerencia a rede: ela escuta em um endereço e uma porta, e protege o acesso com usuário e senha. É
você quem escolhe como o seu celular chega até ela de fora. O guia técnico completo:
https://github.com/Bob56fr/openRemoteTRX/blob/main/docs/acces-distant.md

## 5.1 Escolher: VPN ou porta aberta

| | A. VPN (recomendado) | B. Porta aberta no roteador |
|---|---|---|
| Princípio | uma VPN liga o celular à rede da estação | o roteador redireciona uma porta da Internet para a estação |
| Exemplos | WireGuard (muitas vezes integrado ao roteador), Tailscale, OpenVPN | roteador + nome de domínio + certificado reconhecido |
| Visível pela Internet | nada | a página de login |
| Áudio (WebRTC, UDP) | passa sem problema | passa muitas vezes, **nem sempre** (roteador restritivo, endereço compartilhado pela operadora) |

Na dúvida, escolha a VPN: nada fica exposto, e o áudio passa.

Mais simples ainda, sem configurar nada: o **acesso pela Internet do rf-diy.com** (5.5).

## 5.2 Opção A: VPN

1. Instale a VPN de sua escolha: servidor no roteador ou no PC da estação, cliente no celular.
   Para o Tailscale, um guia específico: https://github.com/Bob56fr/openRemoteTRX/blob/main/docs/acces-distant-tailscale.md
2. **Um perfil de VPN por aparelho**, nunca compartilhado. Dois aparelhos no mesmo perfil roubam o enlace um do
   outro: quedas a cada 15 a 30 segundos.
3. Se a VPN chega **na sua rede local** (VPN do roteador): nada a mudar na estação, use o mesmo endereço de casa. Se
   a VPN dá ao PC da estação **um endereço separado** (Tailscale, WireGuard no PC): execute o assistente de novo
   (menu 2.1, acesso de rede) para que o certificado cubra também esse endereço, depois refaça o pareamento do
   aplicativo (menu 4.1).
4. No celular, em 4G, com a VPN ativa: abra a mesma página `https://<endereco-da-estacao>:8443`.

No Android, só uma VPN pode estar ativa de cada vez. Com o **Android Auto**, passe pelo túnel somente a rede da
estação (não todo o tráfego), senão o carro recusa o enlace: ajustes detalhados no guia técnico, seção
“Android Auto et VPN”.

## 5.3 Opção B: porta aberta no roteador

Reservado a quem conhece o próprio roteador e os certificados.

1. **Verifique se é possível**: compare o endereço “WAN” do seu roteador com o que aparece num site do tipo “qual é
   meu IP”. Se forem diferentes, a sua operadora compartilha o seu endereço (CGNAT): nenhuma porta pode ser aberta,
   use uma VPN.
2. Um **nome de domínio** que aponte para o seu roteador (DNS dinâmico se o endereço mudar).
3. Um **certificado reconhecido**: o mais simples é um proxy HTTPS (Caddy) no PC da estação, que obtém e renova
   sozinho um certificado Let's Encrypt; a estação continua então escutando localmente. Exemplo e ajustes no guia
   técnico, seção “Option B”.
4. No roteador, redirecione a porta 443 (TCP) para o PC da estação.

> **Segurança.** Com uma porta aberta, a **senha é a sua única barreira**: longa e única para cada conta.
> A estação freia as tentativas (5 falhas por minuto e por origem, 30 por quarto de hora e por conta), mas uma senha
> roubada permite transmitir nas suas bandas permitidas. As proteções de transmissão continuam ativas em todos os
> casos, e o temporizador de transmissão do transceptor (parte 1) também.

## 5.4 Testes de fora

Celular **em 4G** (Wi-Fi desligado), carga fantasma no transceptor:

1. A página abre (opção B: cadeado sem aviso).
2. Uma senha errada é recusada.
3. A senha certa conecta: frequência, medidor S, **áudio recebido**.
4. Transmissão na carga fantasma: PTT, depois **STOP**; depois transmita e ative o modo avião: volta à recepção.
5. Se a página abre mas o áudio não se estabelece: é o UDP que não passa (opção B): passe para a VPN.

Em caso de quedas repetidas, o menu 6.4 (Network quality, qualidade da rede) diz qual trecho falha: celular, rede
móvel, túnel, roteador ou estação.

## 5.5 Opção C: acesso pela Internet (rf-diy.com), sem configurar o roteador

Para quem não quer configurar o roteador nem instalar uma VPN. A **própria** estação abre uma conexão de saída para
o relé do rf-diy.com; seu celular a alcança em um endereço do tipo `https://<identificador>.acces.rf-diy.com/`
(identificador longo sorteado, nunca o seu indicativo). A criptografia vai de ponta a ponta com o certificado da
estação: o relé nunca vê o conteúdo, e a senha continua sendo verificada pela estação.

1. Menu 4.7, "Ligar" (ou a caixa do assistente, menu 2.1, ou da instalação expressa: desmarcada por padrão),
   depois reiniciar a estação.
2. O acesso é **pedido**: um minuto depois do início, menu 4.7, "Pedir o acesso". O formulário vem preenchido com
   seu indicativo, seu locator e seu equipamento; adicione seu endereço de e-mail e um comentário, se quiser. Um
   **código de 6 algarismos** chega a esse endereço (veja também a pasta de spam): digite-o no mesmo menu ("Digitar o
   código recebido"). O administrador do rf-diy.com recebe então o seu pedido, com você em cópia.
3. Ele o aceita ou recusa com um motivo; nos dois casos você recebe um e-mail, e o menu 4.7 mostra a resposta.
   Aceito: a estação se inscreve sozinha e o menu 4.7 mostra o **endereço** dela; abra-o no telefone, em 4G como em
   casa, e entre com sua conta. Recusado: você pode responder ao e-mail, ou fazer um novo pedido 24 horas depois.
4. Se todas as vagas estiverem ocupadas no momento (serviço gratuito, número de estações limitado), o menu 4.7 avisa:
   a estação pede uma vaga de novo sozinha a cada 6 horas.
5. **Aplicativo Android**: menu 4.7, “QR code para o aplicativo”; no aplicativo, “Escanear o QR code” na tela
   das estações. O QR code traz o endereço e a impressão digital da **chave da estação**: a cada conexão o
   aplicativo verifica o certificado E essa chave, de modo que nem o relé conseguiria se passar pela sua estação.
   Um QR code por conta de operador; nenhuma senha nele. O Android Auto funciona do mesmo jeito, sem VPN. Uma
   **mensagem do serviço** (manutenção, por exemplo) aparece no menu 4.7, na página e
   no aplicativo (faixa fechada com um toque).
6. Todo dia, a estação verifica nos registros públicos de certificados (Certificate Transparency) que nenhum
   certificado em seu nome foi emitido para uma chave diferente da dela. Se for o caso, o acesso pela Internet é
   FECHADO, um alerta é enviado (se os alertas no telefone estiverem configurados, menu 3.5) e o menu 4.7 explica; a
   estação também avisa o serviço rf-diy.com, confirme ao administrador dele; a opção 7 reabre o acesso só se for uma chave antiga desta estação.

Suas informações (endereço de e-mail, indicativo, locator, equipamento, comentário) ficam guardadas pelo rf-diy.com
enquanto a estação estiver inscrita; uma estação que não se conecta há 60 dias recebe um aviso por e-mail, e é
retirada aos 90 dias.

Limites: **somente operadores** (uma conta de visitante é recusada por este caminho: visitantes pelo roteador ou por
uma VPN); o console na rede (menu 4.6) nunca passa por ele. “Cancelar a inscrição” (menu 4.7) retira a estação do
relé e apaga suas chaves; uma nova inscrição dará um novo endereço. Os testes de 5.4 também valem aqui.
