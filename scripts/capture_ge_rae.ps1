param(
    [string]$TargetUrl = "https://ge.globo.com/pb/futebol/campeonato-paraibano/"
)

Write-Host "Abrindo reverse-api-engineer para: $TargetUrl" -ForegroundColor Cyan
Write-Host "1) Quando o navegador abrir, clique nas setas das rodadas (1a, 2a, 3a...)."
Write-Host "2) Feche o navegador para gerar o cliente Python tipado."

reverse-api-engineer --mode manual "Capture all rounds, matches, and standings endpoints from $TargetUrl and generate a typed Python API client in scripts/ge_api/api_client.py"
