# uninstall_printer.ps1 - Removes the PDF Collector virtual printer and TCP port
$PrinterName = "PDF Collector (Python)"
$PortName    = "PDFCollector_TCP_9100"

Write-Host "Removing virtual printer '$PrinterName'..." -ForegroundColor Yellow

if (Get-Printer -Name $PrinterName -ErrorAction SilentlyContinue) {
    Remove-Printer -Name $PrinterName -ErrorAction SilentlyContinue
    Write-Host "[OK] Removed printer '$PrinterName'." -ForegroundColor Green
} else {
    Write-Host "Printer '$PrinterName' was not installed."
}

Start-Sleep -Seconds 1

if (Get-PrinterPort -Name $PortName -ErrorAction SilentlyContinue) {
    Remove-PrinterPort -Name $PortName -ErrorAction SilentlyContinue
    Write-Host "[OK] Removed TCP/IP port '$PortName'." -ForegroundColor Green
} else {
    Write-Host "Port '$PortName' was not found."
}

Write-Host ""
Write-Host "Cleanup complete." -ForegroundColor Green
Start-Sleep -Seconds 2
exit 0
