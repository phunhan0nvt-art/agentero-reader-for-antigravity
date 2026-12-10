$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$element = [System.Windows.Automation.AutomationElement]
$scope = [System.Windows.Automation.TreeScope]
$condition = [System.Windows.Automation.PropertyCondition]
$button = $condition::new($element::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
$processes = @(Get-Process -Name Antigravity -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
$windows = $element::RootElement.FindAll($scope::Children, [System.Windows.Automation.Condition]::TrueCondition)
$labels = foreach ($window in $windows) {
    if ($window.Current.ProcessId -notin $processes -or $window.Current.IsOffscreen) { continue }
    foreach ($control in $window.FindAll($scope::Descendants, $button)) {
        if (!$control.Current.IsOffscreen -and $control.Current.Name -match '^Select model, current:\s*(.+)$') {
            $Matches[1].Trim()
        }
    }
}
ConvertTo-Json -Compress -InputObject @($labels | Sort-Object -Unique)
