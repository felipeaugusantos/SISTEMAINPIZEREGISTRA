# Política de MFA

Decisão de 31/12/2026 (#320): **toda conta do painel exige MFA ativo**, qualquer que seja o perfil, incluindo `operador`,
`tecnico` e `auditor`. O motivo é que as permissões são concedidas por usuário, então o nome do perfil não diz o que a
conta enxerga. A exigência é aplicada no backend (`obter_usuario_atual`, em `app/auth.py`): sem MFA, as páginas `/admin`
redirecionam para `/configurar-mfa` e as APIs respondem 403.

## O que muda na implantação

Contas sem MFA são levadas a configurá-lo no próximo acesso, inclusive as que já têm sessão aberta. Antes de implantar,
avise os usuários: eles precisam de um aplicativo autenticador.

## Pendências

- **Portal do cliente:** continua sem MFA; decisão adiada.
- **Perda do autenticador:** não há redefinição de MFA por administrador. Quem perde o autenticador e os códigos de
  recuperação depende de alteração direta no banco. Com mais contas obrigadas, esse caso tende a ficar mais frequente.
