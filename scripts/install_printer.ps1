# install_printer.ps1 - Installs the Windows virtual printer pointing to 127.0.0.1:9100
$ErrorActionPreference = "Stop"

$PrinterName = "PDF Collector (Python)"
$PortName    = "PDFCollector_TCP_9100"
$PortNumber  = 9100

Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "  PDF Collector - Windows Virtual Printer Setup"    -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan

$spooler = Get-Service -Name Spooler -ErrorAction SilentlyContinue
if ($spooler -and $spooler.Status -ne "Running") {
    Write-Host "Starting Print Spooler service..."
    Start-Service -Name Spooler
}

$Driver = Get-PrinterDriver -Name "*Print*PDF*" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $Driver) {
    Write-Host ""
    Write-Host "ERROR: 'Microsoft Print To PDF' driver was not found on this PC." -ForegroundColor Red
    Write-Host "Enable it via: Control Panel -> Turn Windows features on or off -> Microsoft Print to PDF"
    Read-Host "Press Enter to exit"
    exit 1
}

if (-not (Get-PrinterPort -Name $PortName -ErrorAction SilentlyContinue)) {
    Add-PrinterPort -Name $PortName -PrinterHostAddress "127.0.0.1" -PortNumber $PortNumber
    Write-Host "[OK] Created TCP/IP port: $PortName (127.0.0.1:$PortNumber)" -ForegroundColor Green
} else {
    Write-Host "[OK] TCP/IP port already exists: $PortName" -ForegroundColor Green
}

if (-not (Get-Printer -Name $PrinterName -ErrorAction SilentlyContinue)) {
    Add-Printer -Name $PrinterName -DriverName $Driver.Name -PortName $PortName
    Write-Host "[OK] Installed virtual printer: '$PrinterName'" -ForegroundColor Green
} else {
    Write-Host "[OK] Virtual printer already exists: '$PrinterName'" -ForegroundColor Green
}

Write-Host ""
Write-Host "Virtual printer setup complete!" -ForegroundColor Green
Start-Sleep -Seconds 2
exit 0
