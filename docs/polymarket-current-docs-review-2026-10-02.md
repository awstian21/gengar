# Revisión de documentación actual de Polymarket — 2026-10-02

## Hallazgo principal

La documentación vigente ya está orientada al **Unified SDK** y a cuentas **Deposit Wallet**. Gengar todavía fija `polymarket-client==0.6.0`; la versión disponible revisada es `0.12.0`. El SDK instalado no expone Session Keys, mientras que `0.12.0` sí expone `authorize_session_key`, `fetch_session_keys`, `create_limit_order`, `place_limit_order` y operaciones de cuenta.

## Arquitectura correcta para esta cuenta

- `RELAYER_API_KEY` + `RELAYER_API_KEY_ADDRESS` autorizan operaciones gasless del wallet.
- El signer privado debe corresponder al `RELAYER_API_KEY_ADDRESS` y al Deposit Wallet que se opera.
- El Deposit Wallet de esta cuenta es `0xcA72912fBc17054bBA0e366189ea163689Ff1689`.
- El saldo pUSD se lee en el Deposit Wallet; no se debe confundir con el efectivo CLOB disponible.
- Las órdenes CLOB tienen sus propias credenciales L2 (`apiKey`, `secret`, `passphrase`) y una firma criptográfica de orden.
- El endpoint Relayer `/submit` acepta headers de Relayer con key/address, pero el cuerpo sigue exigiendo `from`, `to`, `proxyWallet`, `data`, `nonce`, `signature`, `signatureParams` y `type`.

## Flujo recomendado para AutoBTC

1. Migrar el límite al Unified SDK actual y probarlo en un entorno aislado.
2. Verificar identidad: signer, Deposit Wallet, wallet type y API key address.
3. Generar una Session Key nueva y guardarla en el almacén de secretos.
4. Autorizar esa Session Key una sola vez con el owner del Deposit Wallet y Builder API. La autorización expira en 180 días.
5. Crear/derivar credenciales CLOB para la Session Key; no reutilizar un UUID aislado sin `secret` y `passphrase`.
6. Usar la Session Key para las órdenes CLOB de AutoBTC, con `signatureType=3`, límites de gasto y kill switch.
7. Mantener Relayer/Builder solo para acciones de wallet y autorización; nunca enviar una orden real durante el preflight.

## Estado de Gengar

- La lectura de colateral pUSD ya está corregida y separa `account_pusd` de `tradeable_total`.
- El guard de identidad detiene el piloto actual porque el `POLY_PRIVATE_KEY` local todavía deriva una dirección distinta del signer nuevo.
- No se envió ninguna orden ni transacción real.
- La migración de SDK y el alta de Session Key quedan pendientes antes de activar AutoBTC.

## Fuentes oficiales

- [Wallets and Authentication](https://docs.polymarket.com/trading/wallets-auth)
- [Session Keys](https://docs.polymarket.com/trading/session-keys)
- [Migrate from old SDKs to Unified SDKs](https://docs.polymarket.com/migrate/clob-sdk-to-unified-sdk)
- [Submit a transaction](https://docs.polymarket.com/api-reference/relayer/submit-a-transaction)
- [Place Orders](https://docs.polymarket.com/trading/place-orders)
