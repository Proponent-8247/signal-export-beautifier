# Test-only workspace: protect a newly created synthetic-data directory.
$ErrorActionPreference = 'Stop'
if (-not $env:RUNNER_TEMP -or -not $env:GITHUB_ENV) { throw 'GitHub Actions runner required' }
$directory = Join-Path $env:RUNNER_TEMP ("seb-test-" + [Guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $directory) { throw 'Unexpected existing test directory' }
New-Item -ItemType Directory -Path $directory | Out-Null
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
$system = [System.Security.Principal.SecurityIdentifier]::new('S-1-5-18')
$acl = [System.Security.AccessControl.DirectorySecurity]::new()
$acl.SetOwner($user)
$acl.SetAccessRuleProtection($true, $false)
foreach ($sid in @($user, $system)) {
    $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
        $sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
}
Set-Acl -LiteralPath $directory -AclObject $acl
$check = Get-Acl -LiteralPath $directory
if (-not $check.AreAccessRulesProtected) { throw 'Test directory DACL not protected' }
"TEMP=$directory" | Out-File -FilePath $env:GITHUB_ENV -Encoding utf8 -Append
"TMP=$directory" | Out-File -FilePath $env:GITHUB_ENV -Encoding utf8 -Append
"TMPDIR=$directory" | Out-File -FilePath $env:GITHUB_ENV -Encoding utf8 -Append
