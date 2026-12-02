# Generate local Compose secrets once, never overwrite existing files.
param([switch]$Replay)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Use this script on Windows.' }
$root = Split-Path -Parent $PSScriptRoot
$directory = Join-Path $root 'secrets'
New-Item -ItemType Directory -Force -Path $directory | Out-Null
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$acl = New-Object System.Security.AccessControl.DirectorySecurity
$acl.SetAccessRuleProtection($true, $false)
foreach ($id in @($identity.User.Value, 'S-1-5-18', 'S-1-5-32-544')) {
    $principal = New-Object System.Security.Principal.SecurityIdentifier($id)
    $rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
        $principal, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
}
# Apply DACL only; do not request the SACL/SeSecurityPrivilege.
if ($PSVersionTable.PSEdition -eq 'Core') {
    [System.IO.FileSystemAclExtensions]::SetAccessControl([System.IO.DirectoryInfo]::new($directory), $acl)
} else {
    [System.IO.Directory]::SetAccessControl($directory, $acl)
}
$utf8 = New-Object System.Text.UTF8Encoding($false)
function Write-NewSecret([string]$name, [string]$value) {
    $path = Join-Path $directory $name
    if (Test-Path -LiteralPath $path) { return }
    $stream = [System.IO.File]::Open($path, [System.IO.FileMode]::CreateNew)
    try {
        $bytes = $utf8.GetBytes($value)
        try { $stream.Write($bytes, 0, $bytes.Length) }
        finally { [Array]::Clear($bytes, 0, $bytes.Length) }
    }
    finally { $stream.Dispose() }
    Write-Host "Created $name"
}
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try {
    foreach ($name in @('postgres_admin_password', 'postgres_password', 'jwt_secret_key', 'redis_password', 'ai_service_token')) {
        if (Test-Path -LiteralPath (Join-Path $directory $name)) { continue }
        $bytes = New-Object byte[] 32
        try {
            $rng.GetBytes($bytes)
            Write-NewSecret $name ([BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant())
        }
        finally { [Array]::Clear($bytes, 0, $bytes.Length) }
    }
}
finally { $rng.Dispose() }
$providers = if ($Replay) { @() } else { @('groq', 'tavily') }
foreach ($provider in $providers) {
    $name = $provider + '_api_key'
    if (Test-Path -LiteralPath (Join-Path $directory $name)) { continue }
    $secure = Read-Host "$provider API key (input hidden)" -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        $value = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr).Trim()
        if ([string]::IsNullOrWhiteSpace($value)) { throw "$provider key cannot be empty." }
        Write-NewSecret $name $value
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
        $secure.Dispose()
        Remove-Variable value -ErrorAction SilentlyContinue
    }
}
$required = @('postgres_admin_password','postgres_password','jwt_secret_key','redis_password','ai_service_token')
$required += @($providers | ForEach-Object { $_ + '_api_key' })
foreach ($name in $required) {
    $path = Join-Path $directory $name
    if ((Get-Item -LiteralPath $path).Length -eq 0) { throw "Empty secret: $name" }
}
Write-Host 'Secrets are ready. Existing files were not overwritten.'
