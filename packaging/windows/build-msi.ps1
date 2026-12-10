[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$')]
    [string]$Version,
    [string]$Python = 'python',
    [string]$BuildDir,
    [string]$DistDir
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Build the MSI on Windows x64.' }
$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
if (-not $BuildDir) { $BuildDir = Join-Path $ProjectDir 'build/windows' }
if (-not $DistDir) { $DistDir = Join-Path $ProjectDir 'dist/windows' }
$BuildDir = [IO.Path]::GetFullPath($BuildDir)
$DistDir = [IO.Path]::GetFullPath($DistDir)
$ProductVersion = $Version.Split('-')[0]
$Parts = $ProductVersion.Split('.')
if ([int]$Parts[0] -gt 255 -or [int]$Parts[1] -gt 255 -or [int]$Parts[2] -gt 65535) {
    throw 'MSI version must fit 255.255.65535.'
}
New-Item -ItemType Directory -Force $BuildDir, $DistDir | Out-Null
Get-Command wix -ErrorAction Stop | Out-Null
& $Python -m PyInstaller --noconfirm --clean --workpath (Join-Path $BuildDir 'pyinstaller') `
    --distpath $DistDir (Join-Path $ProjectDir 'packaging/netlabs-sim-studio.spec')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
$Bundle = Join-Path $DistDir 'netlabs-sim-studio'
if (-not (Test-Path (Join-Path $Bundle 'netlabs-sim-studio.exe'))) { throw 'Frozen executable missing.' }
$Icon = Join-Path $BuildDir 'netlabs-sim-studio.ico'
& $Python (Join-Path $PSScriptRoot 'make-icon.py') $Icon
if ($LASTEXITCODE -ne 0) { throw 'ICO generation failed.' }

# Generate one stable component per installed file. XmlDocument escapes paths
# containing spaces, ampersands, etc.; no heat/commercial harvesting extension.
$Namespace = 'http://wixtoolset.org/schemas/v4/wxs'
$Manifest = [xml]"<Wix xmlns='$Namespace'><Fragment><DirectoryRef Id='INSTALLFOLDER'/><ComponentGroup Id='ApplicationFiles'/></Fragment></Wix>"
$DirectoryRoot = $Manifest.DocumentElement.FirstChild.FirstChild
$Group = $Manifest.DocumentElement.FirstChild.LastChild
$Directories = @{ '' = $DirectoryRoot }
$Hasher = [Security.Cryptography.SHA256]::Create()
function PathHash([string]$Relative) {
    $Bytes = $Hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes('netlabs-sim-studio/' + $Relative.ToLowerInvariant()))
    return ([BitConverter]::ToString($Bytes)).Replace('-', '').Substring(0, 32)
}
function AddElement($Parent, [string]$Name, [hashtable]$Attributes) {
    $Node = $Manifest.CreateElement($Name, $Namespace)
    foreach ($Key in $Attributes.Keys) { $Node.SetAttribute($Key, [string]$Attributes[$Key]) }
    [void]$Parent.AppendChild($Node)
    return $Node
}
try {
    foreach ($File in (Get-ChildItem -LiteralPath $Bundle -Recurse -File | Sort-Object FullName)) {
        $Relative = [IO.Path]::GetRelativePath($Bundle, $File.FullName).Replace('\', '/')
        $ParentPath = ''
        $Directory = [IO.Path]::GetDirectoryName($Relative).Replace('\', '/')
        foreach ($Part in ($Directory.Split('/') | Where-Object { $_ })) {
            $CurrentPath = if ($ParentPath) { "$ParentPath/$Part" } else { $Part }
            if (-not $Directories.ContainsKey($CurrentPath)) {
                $Directories[$CurrentPath] = AddElement $Directories[$ParentPath] 'Directory' @{
                    Id = ('dir_' + (PathHash $CurrentPath)); Name = $Part
                }
            }
            $ParentPath = $CurrentPath
        }
        $Hash = PathHash $Relative
        $DirectoryId = if ($ParentPath) { $Directories[$ParentPath].GetAttribute('Id') } else { 'INSTALLFOLDER' }
        $Component = AddElement $Group 'Component' @{
            Id = ('cmp_' + $Hash); Guid = ([guid]::ParseExact($Hash, 'N').ToString('B'))
            Directory = $DirectoryId; Bitness = 'always64'
        }
        [void](AddElement $Component 'File' @{ Id = ('file_' + $Hash); Source = $File.FullName; KeyPath = 'yes' })
    }
} finally { $Hasher.Dispose() }
$ManifestPath = Join-Path $BuildDir 'application-files.wxs'
$Manifest.Save($ManifestPath)
$Installer = Join-Path $DistDir "netlabs-sim-studio-$Version-x64.msi"
& wix build -arch x64 -d "ProductVersion=$ProductVersion" -d "IconPath=$Icon" `
    -out $Installer (Join-Path $PSScriptRoot 'netlabs-sim-studio.wxs') $ManifestPath
if ($LASTEXITCODE -ne 0) { throw 'WiX build failed.' }
Write-Output "MSI ready: $Installer"
