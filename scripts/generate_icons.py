from pathlib import Path
import subprocess,sys
from PIL import Image
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication,QImage,QPainter
from PyQt6.QtSvg import QSvgRenderer
ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/"assets"
app=QGuiApplication.instance() or QGuiApplication([])
renderer=QSvgRenderer(str(OUT/"clay-qr-studio.svg"))
if not renderer.isValid(): raise SystemExit("Invalid app SVG icon")
images={}
for size in (16,24,32,48,64,128,256,512):
    q=QImage(size,size,QImage.Format.Format_ARGB32_Premultiplied); q.fill(Qt.GlobalColor.transparent)
    p=QPainter(q); renderer.render(p); p.end()
    ptr=q.bits()
    ptr.setsize(q.sizeInBytes())
    images[size]=Image.frombytes("RGBA",(size,size),bytes(ptr),"raw","BGRA")
images[256].save(OUT/"clay-qr-studio.png")
images[256].save(OUT/"clay-qr-studio.ico",format="ICO",sizes=[(n,n) for n in (16,24,32,48,64,128,256)])
if sys.platform=="darwin":
    iconset=OUT/"clay-qr-studio.iconset"; iconset.mkdir(exist_ok=True)
    for size in (16,32,128,256,512):
        images[size].save(iconset/f"icon_{size}x{size}.png")
        images[min(size*2,512)].save(iconset/f"icon_{size}x{size}@2x.png")
    subprocess.run(["iconutil","-c","icns",str(iconset),"-o",str(OUT/"clay-qr-studio.icns")],check=True)
