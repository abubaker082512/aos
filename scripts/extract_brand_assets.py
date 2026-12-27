"""Generate transparent high-resolution brand & favicon assets from D:\\AGENT OS\\assets.

Outputs into backend/static/img/brand/:
- agentos-emblem.png (transparent Cyber-A mark)
- agentos-wordmark-dark.png (transparent white+cyan wordmark for dark/royal-blue panels)
- agentos-wordmark-light.png (transparent navy+cyan wordmark for white navbars/sidebars)
- favicon.png (64x64 transparent favicon)
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS_DIR = ROOT.parents[1] / "assets"
BRAND_OUT = ROOT / "backend" / "static" / "img" / "brand"

PS_SCRIPT = r"""
Add-Type -AssemblyName System.Drawing
$assetsDir = $env:AOS_ASSETS_DIR
$outDir = $env:AOS_BRAND_OUT
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

# 1. High-res transparent Cyber-A Emblem (320px height) + 64x64 Favicon
$src1 = [System.Drawing.Bitmap]::new((Join-Path $assetsDir "LOGO.jpeg"))
$h1 = 260
$w1 = [int][Math]::Round($src1.Width * ($h1 / [double]$src1.Height))
$bmp1 = [System.Drawing.Bitmap]::new($w1, $h1, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$g1 = [System.Drawing.Graphics]::FromImage($bmp1)
$g1.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$g1.DrawImage($src1, 0, 0, $w1, $h1)
$g1.Dispose(); $src1.Dispose()

$visited = New-Object 'bool[,]' $w1, $h1
$q = [System.Collections.Generic.Queue[System.Drawing.Point]]::new()
foreach ($pt in @([System.Drawing.Point]::new(0,0), [System.Drawing.Point]::new($w1-1,0), [System.Drawing.Point]::new(0,$h1-1), [System.Drawing.Point]::new($w1-1,$h1-1))) {
  $q.Enqueue($pt); $visited[$pt.X, $pt.Y] = $true
}
while ($q.Count -gt 0) {
  $p = $q.Dequeue()
  $c = $bmp1.GetPixel($p.X, $p.Y)
  $lum = ($c.R + $c.G + $c.B) / 3.0
  $maxDiff = [Math]::Max([Math]::Abs($c.R - $c.G), [Math]::Abs($c.G - $c.B))
  if ($lum -ge 243 -and $maxDiff -le 12) {
    $bmp1.SetPixel($p.X, $p.Y, [System.Drawing.Color]::FromArgb(0, 255, 255, 255))
    foreach ($d in @(@(1,0),@(-1,0),@(0,1),@(0,-1))) {
      $nx = $p.X + $d[0]; $ny = $p.Y + $d[1]
      if ($nx -ge 0 -and $nx -lt $w1 -and $ny -ge 0 -and $ny -lt $h1 -and -not $visited[$nx,$ny]) {
        $visited[$nx,$ny] = $true; $q.Enqueue([System.Drawing.Point]::new($nx,$ny))
      }
    }
  } elseif ($lum -ge 225 -and $maxDiff -le 18) {
    $alpha = [int][Math]::Max(0, [Math]::Min(255, (245 - $lum) * 12))
    $bmp1.SetPixel($p.X, $p.Y, [System.Drawing.Color]::FromArgb($alpha, $c.R, $c.G, $c.B))
  }
}
$bmp1.Save((Join-Path $outDir "agentos-emblem.png"), [System.Drawing.Imaging.ImageFormat]::Png)

$fav = [System.Drawing.Bitmap]::new(64, 64, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$gFav = [System.Drawing.Graphics]::FromImage($fav)
$gFav.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$scaleFav = [Math]::Min(60.0 / $w1, 60.0 / $h1)
$fw = [int][Math]::Round($w1 * $scaleFav); $fh = [int][Math]::Round($h1 * $scaleFav)
$gFav.DrawImage($bmp1, [int]((64 - $fw)/2), [int]((64 - $fh)/2), $fw, $fh)
$gFav.Dispose()
$fav.Save((Join-Path $outDir "favicon.png"), [System.Drawing.Imaging.ImageFormat]::Png)
$fav.Dispose(); $bmp1.Dispose()

# 2. High-res transparent Wordmarks (dark-surface white+cyan & light-surface navy+cyan)
$src2 = [System.Drawing.Bitmap]::new((Join-Path $assetsDir "LOGO FULL With text.jpeg"))
$cx = [int]($src2.Width * 0.345); $cy = [int]($src2.Height * 0.25)
$cw = [int]($src2.Width * 0.583); $ch = [int]($src2.Height * 0.47)
$h2 = 128; $w2 = [int][Math]::Round($cw * ($h2 / [double]$ch))
$bmpRaw = [System.Drawing.Bitmap]::new($w2, $h2, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$g2 = [System.Drawing.Graphics]::FromImage($bmpRaw)
$g2.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$g2.DrawImage($src2, [System.Drawing.Rectangle]::new(0,0,$w2,$h2), [System.Drawing.Rectangle]::new($cx,$cy,$cw,$ch), [System.Drawing.GraphicsUnit]::Pixel)
$g2.Dispose(); $src2.Dispose()

$bmpOnDark = [System.Drawing.Bitmap]::new($w2, $h2, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$bmpOnWhite = [System.Drawing.Bitmap]::new($w2, $h2, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
for ($y = 0; $y -lt $h2; $y++) {
  for ($x = 0; $x -lt $w2; $x++) {
    if ($x -gt ($w2 * 0.89) -and $y -gt ($h2 * 0.66)) {
      $bmpOnDark.SetPixel($x, $y, [System.Drawing.Color]::FromArgb(0,0,0,0))
      $bmpOnWhite.SetPixel($x, $y, [System.Drawing.Color]::FromArgb(0,0,0,0))
      continue
    }
    $c = $bmpRaw.GetPixel($x, $y)
    $sigG = [Math]::Max(0, $c.G - 22) / 220.0
    $sigB = [Math]::Max(0, $c.B - 44) / 211.0
    $sigR = [Math]::Max(0, $c.R - 10) / 245.0
    $aFloat = [Math]::Min(1.0, [Math]::Max($sigR, [Math]::Max($sigG, $sigB)) * 1.12)
    if ($aFloat -lt 0.06) {
      $bmpOnDark.SetPixel($x, $y, [System.Drawing.Color]::FromArgb(0,0,0,0))
      $bmpOnWhite.SetPixel($x, $y, [System.Drawing.Color]::FromArgb(0,0,0,0))
    } else {
      $alpha = [int][Math]::Round($aFloat * 255)
      if (($c.B - $c.R) -gt 65) {
        $bmpOnDark.SetPixel($x, $y, [System.Drawing.Color]::FromArgb($alpha, 0, 232, 255))
        $bmpOnWhite.SetPixel($x, $y, [System.Drawing.Color]::FromArgb($alpha, 0, 142, 218))
      } else {
        $bmpOnDark.SetPixel($x, $y, [System.Drawing.Color]::FromArgb($alpha, 255, 255, 255))
        $bmpOnWhite.SetPixel($x, $y, [System.Drawing.Color]::FromArgb($alpha, 11, 31, 58))
      }
    }
  }
}
$bmpOnDark.Save((Join-Path $outDir "agentos-wordmark-dark.png"), [System.Drawing.Imaging.ImageFormat]::Png)
$bmpOnWhite.Save((Join-Path $outDir "agentos-wordmark-light.png"), [System.Drawing.Imaging.ImageFormat]::Png)
$bmpRaw.Dispose(); $bmpOnDark.Dispose(); $bmpOnWhite.Dispose()
"""


def main() -> None:
    BRAND_OUT.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ASSETS_DIR / "LOGO.jpeg", BRAND_OUT / "agentos-logo-original.jpg")
    shutil.copy2(
        ASSETS_DIR / "LOGO FULL With text.jpeg",
        BRAND_OUT / "agentos-lockup-original.jpg",
    )
    env = dict(**__import__("os").environ)
    env["AOS_ASSETS_DIR"] = str(ASSETS_DIR)
    env["AOS_BRAND_OUT"] = str(BRAND_OUT)
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", PS_SCRIPT],
        env=env,
        check=True,
    )
    print(f"Brand assets written to {BRAND_OUT}")


if __name__ == "__main__":
    main()
