# Scripts

Automações operacionais do projeto. Os scripts `.ps1` e `.bat` são para o **Windows**
(máquina do operador) e calculam caminhos a partir da própria pasta (`$PSScriptRoot`,
`%~dp0`); por isso devem permanecer aqui. Os scripts de servidor (Linux/VPS) ficam em
[`docker/`](../docker/).

| Script | Para quê |
| --- | --- |
| `aplicar-p2.ps1` | Aplica migrations, lint, testes e E2E (gates de escala e qualidade) |
| `validate_rc.ps1` | Validação do Release Candidate: testes Python, sintaxe JS e E2E |
| `backup-banco.ps1` · `instalar-backup-diario.ps1` | Backup local do banco e seu agendamento diário |
| `restaurar-banco.ps1` | Restauração do banco a partir de um backup (exige `-Confirmar`) |
| `baixar-backup-producao.bat` · `instalar-backup-producao-diario.ps1` | Baixa o dump de produção para esta máquina e agenda a tarefa |
| `sincronizar-backup-vps-pc.ps1` | Sincroniza os backups da VPS para o PC (ver `docs/seguranca-semana1-runbook.md`) |
| `enviar-cnpj-rfb-para-vps.bat` · `instalar-envio-cnpj-rfb-agendado.bat` | Envia os arquivos de CNPJ da Receita para a VPS e agenda o envio |
| `iniciar-acesso-externo.ps1` · `instalar-inicializacao.ps1` | Sobe o acesso externo e o registra para iniciar com o Windows |

Documentação de backup e recuperação: [`docs/operacao-recuperacao-desastre.md`](../docs/operacao-recuperacao-desastre.md).
