# The services that reduce_memory.ps1 disables, and the start type of each before the change.
# The values were read on zotac1 on 2026-10-07. Start: 2 = automatic, 3 = manual, 4 = disabled.
# Do not run this file. reduce_memory.ps1 and recovery.ps1 load it. To change the list, edit only this file.

$VoiceCodeServices = [ordered]@{
    'WSearch'               = 2   # Windows Search
    'SysMain'               = 2   # Superfetch
    'Spooler'               = 2   # Print Spooler
    'stisvc'                = 2   # Windows Image Acquisition
    'DoSvc'                 = 2   # Delivery Optimization (delayed start)
    'bthserv'               = 3   # Bluetooth Support
    'BTAGService'           = 3   # Bluetooth Audio Gateway
    'BthAvctpSvc'           = 3   # Bluetooth AVCTP
    'SEMgrSvc'              = 3   # Payments and NFC
    'TabletInputService'    = 3   # Touch keyboard and handwriting panel
    'WbioSrvc'              = 3   # Windows Biometric
    'igccservice'           = 2   # Intel Graphics Command Center
    'igfxCUIService2.0.0.0' = 2   # Intel HD Graphics Control Panel
    'cplspcon'              = 2   # Intel Content Protection HDCP
    'cphs'                  = 3   # Intel Content Protection HECI
    'jhi_service'           = 2   # Intel Dynamic Application Loader
    'TrkWks'                = 2   # Distributed Link Tracking
    'SSDPSRV'               = 3   # SSDP Discovery
    'PcaSvc'                = 3   # Program Compatibility Assistant
    'DPS'                   = 2   # Diagnostic Policy
    'WdiServiceHost'        = 3   # Diagnostic Service Host
    'WdiSystemHost'         = 3   # Diagnostic System Host
    'DusmSvc'               = 2   # Data Usage
    'RasMan'                = 2   # Remote Access Connection Manager
    'SstpSvc'               = 3   # Secure Socket Tunneling Protocol
    'CDPSvc'                = 2   # Connected Devices Platform (delayed start)
    'CDPUserSvc'            = 2   # Connected Devices Platform, per user
    'OneSyncSvc'            = 2   # Sync Host, per user
    'MapsBroker'            = 2   # Downloaded Maps Manager (delayed start; Windows default)
    'RmSvc'                 = 3   # Radio Management
}

# SvcHostSplitThresholdInKB: below this RAM size, Windows groups services into shared svchost processes.
$SplitThresholdDefaultKB = 0x380000   # Windows default: 3.5 GB
$SplitThresholdNewKB     = 0x800000   # 8 GB: more than the RAM of zotac1, so Windows groups the services

$ServicesKey = 'HKLM:\SYSTEM\CurrentControlSet\Services'
$ControlKey  = 'HKLM:\SYSTEM\CurrentControlSet\Control'
