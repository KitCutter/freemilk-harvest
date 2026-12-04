# Set the FreeMilk Google credentials as GitHub Actions secrets.
# The values are read with masked input, held only in memory, and piped
# straight to `gh secret set` — never echoed, never written to disk,
# never on a command line.
$ErrorActionPreference = 'Stop'
$repo = 'KitCutter/freemilk-harvest'
$gh   = 'C:\Program Files\GitHub CLI\gh.exe'

foreach ($name in @('MILQ_EMAIL', 'MILQ_PASSWORD')) {
    $secure = Read-Host -AsSecureString -Prompt $name
    $bstr   = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        if ([string]::IsNullOrWhiteSpace($plain)) {
            Write-Host "$name is empty, skipping" -ForegroundColor Yellow
            continue
        }
        $plain.TrimEnd("`r", "`n") | & $gh secret set $name -R $repo
        if ($LASTEXITCODE -eq 0) {
            Write-Host "$name set ($($plain.Length) chars)" -ForegroundColor Green
        } else {
            Write-Host "$name failed (exit $LASTEXITCODE)" -ForegroundColor Red
        }
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        $plain = $null
    }
}

Write-Host "`nStored secrets:" -ForegroundColor Cyan
& $gh secret list -R $repo
