# Makes COMPUTER-GENERATED English test recordings (made-up sentences, no real people) with Windows voices.
#
#   powershell -ExecutionPolicy Bypass -File .\make_synthetic_speech.ps1 -Out D:\some\folder\outside\the\project
#
# Writes WAV files and manifest.csv for evaluate_speech.py. Needs no download.
param([Parameter(Mandatory = $true)][string]$Out)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
New-Item -ItemType Directory -Force $Out | Out-Null

# group | sentence | medicine names that must survive (semicolon separated)
$sentences = @(
    'medicine|I take metformin 500 milligrams twice a day.|metformin'
    'medicine|I took two tablets of paracetamol 650 at 9 this morning.|paracetamol'
    'medicine|My doctor gave me amlodipine 5 milligrams for blood pressure.|amlodipine'
    'medicine|I am allergic to penicillin and ibuprofen.|penicillin;ibuprofen'
    'medicine|I use an insulin injection of 12 units before dinner.|insulin'
    'negation|I do not have chest pain.|'
    'negation|I have no fever, but I have a bad cough.|'
    'negation|There is no vomiting and no diarrhoea.|'
    'negation|I never had breathing difficulty before today.|'
    'symptom|I have had a headache and dizziness for 3 days.|'
    'symptom|My stomach hurts and I feel nauseous after eating.|'
    'symptom|I have swelling and pain in my left knee since 15 days.|'
    'symptom|There is burning when I pass urine, and lower back pain.|'
    'symptom|I suddenly have severe chest pain and cannot breathe properly.|'
    'short|No.|'
    'short|Yes, since yesterday.|'
)
$voices = 'Microsoft David Desktop', 'Microsoft Zira Desktop', 'Microsoft Hazel Desktop'
$speeds = [ordered]@{ slow = -4; normal = 0; fast = 4 }

$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono')
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
$rows = @()
foreach ($voice in $voices) {
    $speaker.SelectVoice($voice)
    $short = $voice.Split(' ')[1]
    foreach ($speed in $speeds.Keys) {
        $speaker.Rate = $speeds[$speed]
        $i = 0
        foreach ($entry in $sentences) {
            $i++
            $group, $text, $medicines = $entry.Split('|')
            $file = '{0:d2}_{1}_{2}.wav' -f $i, $short, $speed
            $speaker.SetOutputToWaveFile((Join-Path $Out $file), $format)
            $speaker.Speak($text)
            $speaker.SetOutputToNull()
            $rows += [pscustomobject]@{ file = $file; language = 'en'; group = $group; speed = $speed
                voice = $short; reference = $text; medicines = $medicines; source = 'synthetic' }
        }
    }
}
$speaker.Dispose()
$rows | Export-Csv -Path (Join-Path $Out 'manifest.csv') -NoTypeInformation -Encoding UTF8
Write-Host "$($rows.Count) synthetic recordings written to $Out"
