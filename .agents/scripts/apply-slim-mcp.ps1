param(
    [switch]$DryRun = $true,
    [string]$DevProjectRef = "",
    [string]$ConfigPath = "$env:USERPROFILE\.gemini\config\mcp_config.json"
)

$ErrorActionPreference = "Stop"
$ProdRef = "azqzbuwbmvmlxgnphwsx"
$SlimUrl = "https://mcp.supabase.com/mcp?project_ref=$DevProjectRef&read_only=true&features=database%2Cdocs"

if (-not (Test-Path $ConfigPath)) {
    Write-Error "MCP config file not found: $ConfigPath"
    exit 1
}

$raw = [System.IO.File]::ReadAllText($ConfigPath, [System.Text.Encoding]::UTF8)
$cfg = $raw | ConvertFrom-Json
if ($null -eq $cfg.mcpServers) {
    Write-Error "Invalid mcp_config.json: missing mcpServers object."
    exit 1
}

$removed = New-Object System.Collections.Generic.List[string]
$kept = New-Object System.Collections.Generic.List[string]
$newServers = [ordered]@{}

foreach ($prop in $cfg.mcpServers.PSObject.Properties) {
    $name = $prop.Name
    if ($name -eq "github" -or $name -eq "playwright") {
        $removed.Add($name)
        continue
    }
    if ($name -eq "supabase") {
        $targetRef = if ([string]::IsNullOrWhiteSpace($DevProjectRef)) { "REPLACE_WITH_SUPABASE_DEV_BRANCH_REF" } else { $DevProjectRef }
        $newServers[$name] = [ordered]@{
            disabled  = $false
            serverUrl = "https://mcp.supabase.com/mcp?project_ref=$targetRef&read_only=true&features=database%2Cdocs"
        }
        $kept.Add("$name (read_only=true, features=database,docs)")
        continue
    }
    $newServers[$name] = $prop.Value
    $kept.Add($name)
}

if (-not $DryRun) {
    if ([string]::IsNullOrWhiteSpace($DevProjectRef)) {
        Write-Error "Refusing to apply: -DevProjectRef is required when -DryRun:`$false."
        exit 2
    }
    if ($DevProjectRef.Trim().ToLower() -eq $ProdRef) {
        Write-Error "Refusing to apply: -DevProjectRef cannot be production project ref '$ProdRef'."
        exit 2
    }
}

$outObj = [ordered]@{ mcpServers = $newServers }
$outJson = $outObj | ConvertTo-Json -Depth 10

Write-Output "ConfigPath: $ConfigPath"
Write-Output "Mode: $(if ($DryRun) { 'DRY-RUN (no changes written)' } else { 'APPLY' })"
Write-Output "Removed MCP servers: $(if ($removed.Count -gt 0) { $removed -join ', ' } else { 'none' })"
Write-Output "Retained MCP servers: $($kept -join ', ')"
Write-Output "--- Proposed mcp_config.json ---"
Write-Output $outJson

if (-not $DryRun) {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($ConfigPath, $outJson + "`n", $utf8NoBom)
    Write-Output "Wrote slim MCP config (UTF-8 without BOM) to $ConfigPath"
}
exit 0
