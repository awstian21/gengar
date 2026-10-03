# Wallet piloto y colateral de Polymarket

## Qué ocurrió

Las credenciales Builder y Relayer autenticaban la integración, pero no
autorizaban una orden con el saldo del usuario. Para autorizar órdenes se creó
una wallet piloto cuyo `POLYMARKET_PRIVATE_KEY` vive únicamente en `.env`.

La primera ejecución se detuvo de forma segura antes de enviar una orden. El
saldo de $16.85 estaba en una Deposit Wallet distinta y Polymarket respondió
que la wallet piloto no era su propietaria. Por tanto, el saldo visible no era
colateral ejecutable para el signer piloto.

## Estado

La implementación del signer está terminada y verificada: la private key local
deriva la dirección pública de la wallet piloto. Builder y Relayer se mantienen
para la autenticación de infraestructura; el signer autoriza las órdenes.

Para operar, el colateral debe estar asociado a la wallet piloto. Se está
transfiriendo el saldo de la Deposit Wallet a esa wallet antes de reiniciar
AutoBTC.

## Controles

- La private key no se versiona ni se registra; `.env` está ignorado por Git.
- AutoBTC opera sólo BTC con $1 máximo por orden, una posición y $2 de pérdida
  diaria máxima durante el piloto.
- El proceso bloquea cualquier orden si no puede verificar colateral ejecutable.
