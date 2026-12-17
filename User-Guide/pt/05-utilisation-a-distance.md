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
