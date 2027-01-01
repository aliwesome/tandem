"""Draws the app icons and the logo. Needs rsvg-convert and Pillow. Run it inside art/."""
import subprocess
from PIL import Image
MARK='''<g fill="none" stroke-width="74"><circle cx="385" cy="545" r="168" stroke="#4a9bf5"/><circle cx="639" cy="479" r="168" stroke="#ff7d3a"/></g>
<path d="M{a}" fill="none" stroke="#4a9bf5" stroke-width="74"/>'''
import math
# the blue ring passes over the orange one at the lower crossing, so the two are linked
a0,a1=math.radians(-14.6),math.radians(62)
p=lambda t:(385+168*math.cos(t),545+168*math.sin(t))
x0,y0=p(a0);x1,y1=p(a1)
mark=MARK.replace("{a}",f"{x0:.1f} {y0:.1f}A168 168 0 0 1 {x1:.1f} {y1:.1f}")
bg='<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2a333d"/><stop offset="1" stop-color="#12171c"/></linearGradient></defs>'
ios=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">{bg}<rect width="1024" height="1024" fill="url(#g)"/><g transform="translate(512 512) scale(1.28) translate(-512 -512)">{mark}</g></svg>'
mac=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">{bg}<rect x="100" y="100" width="824" height="824" rx="186" fill="url(#g)"/><g transform="translate(512 512) scale(1.05) translate(-512 -512)">{mark}</g></svg>'
for n,s in (("ios",ios),("mac",mac)):
    open(f"{n}.svg","w").write(s); subprocess.run(["rsvg-convert","-w","1024",f"{n}.svg","-o",f"{n}.png"],check=True)
Image.open("ios.png").convert("RGB").save("../tandem/ios/AppIcon.png")
m=Image.open("mac.png"); m.save("../macos/icon.icns"); m.resize((512,512),Image.LANCZOS).save("../tandem/web/icon.png")
open("../tandem/web/mark.svg","w").write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="180 274 664 476">{mark}</svg>')
subprocess.run(["rsvg-convert","-w","504","../tandem/web/mark.svg","-o","../tandem/ios/Mark.png"],check=True)
