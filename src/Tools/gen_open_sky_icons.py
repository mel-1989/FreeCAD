#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-2.1-or-later
"""Generates the Open Sky icon set into src/Gui/Stylesheets/icons_open_sky/.

Usage: python3 gen_open_sky_icons.py [OUTPUT_DIR]

Each icon is drawn on a 24 px grid with a 1.5 px round stroke in the ink colour #14213d.
Tinted shapes (material added, the thing acted on) are filled with the tint colour #3340e8 at
22 % opacity, dashed outlines mean material removed or hidden, solid dots are points. At run
time the BitmapFactory replaces the two colours with the IconInkColor and IconTintColor
parameters of the active theme. Style classes are written as presentation attributes because
Qt's SVG renderer does not reliably support CSS classes.

The same drawing is installed under every FreeCAD pixmap name listed in NAMES, so the toolbar
button, the menu entry, the drop-down members and the tree icon of a feature agree.
"""
import os
import re
import sys

INK = "#14213d"
TINT = "#3340e8"

# --- drawings: name -> SVG fragments with class="t" (tint), "d" (dashed), "k" (dot) ---
ICONS={}
def I(n,s): ICONS[n]=s
BOXO='M3 9.5 12 5l9 4.5v6L12 20.5 3 15.5z'
I('new','<path d="M6 3.5h8l4 4V20.5H6z"/><path d="M14 3.5v4h4"/><path d="M12 11v6M9 14h6"/>')
I('open','<path d="M3.5 7.5v11h17v-9h-9l-2-2h-6z"/><path d="M3.5 11.5h17" class="t"/>')
I('save','<path d="M5 4.5h11l3 3v12H5z"/><path d="M8.5 4.5v4.5h6V4.5"/><rect x="8" y="13" width="8" height="6.5" class="t"/>')
I('undo','<path d="M8.5 7.5 4 12l4.5 4.5"/><path d="M5 12h9a4 4 0 0 1 0 8h-4"/>')
I('redo','<g transform="matrix(-1 0 0 1 24 0)"><path d="M8.5 7.5 4 12l4.5 4.5"/><path d="M5 12h9a4 4 0 0 1 0 8h-4"/></g>')
I('recompute','<path d="M19 10a7.5 7.5 0 0 0-13.2-2.5"/><path d="M5.8 3.5v4h4"/><path d="M5 14a7.5 7.5 0 0 0 13.2 2.5"/><path d="M18.2 20.5v-4h-4"/>')
I('fitall','<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/><rect x="9" y="9" width="6" height="6" class="d"/>')
I('fitsel','<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/><rect x="8.5" y="8.5" width="7" height="7" class="t"/>')
I('iso','<path d="M12 4 20 8.5v7L12 20l-8-4.5v-7z"/><path d="M12 13V20M4 8.5 12 13l8-4.5"/><path d="M12 4 20 8.5 12 13 4 8.5z" class="t"/>')
I('front','<path d="M5 6 8 3.5h11.5M19.5 3.5V15L19 18"/><rect x="5" y="6" width="14" height="12" class="t"/>')
I('drawstyle','<path d="M12 4 20 8.5v7L12 20l-8-4.5v-7z"/><path d="M12 13v7M4 8.5 12 13l8-4.5" class="d"/>')
I('section','<path d="M12 4 20 8.5v7L12 20l-8-4.5v-7z"/><path d="M2.5 13 12 18l9.5-5L12 8z" class="t"/>')
I('measure','<path d="M4 16 16 4l4 4L8 20z"/><path d="M8.5 11.5l2 2M11.5 8.5l2 2M5.8 14.2l1.4 1.4"/>')
I('newbody','<path d="M12 3.5 19.5 7.7v8.6L12 20.5 4.5 16.3V7.7z" class="d"/><path d="M12 9v6M9 12h6"/>')
I('newsketch','<path d="M3 17 9 13.5l9 4.6-6 3z" class="t"/><path d="M15.5 3.5 19 7 11 15l-4 .8.8-4z"/>')
I('editsketch','<path d="M3 17 9 13.5l9 4.6-6 3z" class="t"/><path d="M6.5 11c2.2-6 7.5-6 10.5-1.5"/><circle cx="6.5" cy="11" r="1.4" class="k"/><circle cx="17" cy="9.5" r="1.4" class="k"/>')
I('datum','<path d="M4 15.5 12 11.5l8 4-8 4z" class="t"/><path d="M12 3.5v8"/><circle cx="12" cy="11.5" r="1.5" class="k"/>')
I('binder','<rect x="3.5" y="9" width="10" height="9" rx="2.5"/><rect x="10.5" y="6" width="10" height="9" rx="2.5" class="t"/>')
I('clone','<path d="M4 10 9.5 7l5.5 3v6l-5.5 3L4 16z"/><path d="M4 10l5.5 3 5.5-3M9.5 13v6"/><path d="M12 5.5 17.5 3 21 5v6l-2.5 1.5" class="d"/>')
# additive (tinted) / subtractive (dashed) pairs
def pair(n,body_a,body_s,): I('a_'+n,body_a); I('s_'+n,body_s)
I('pad','<path d="M3 16 12 20.5 21 16 12 11.5z"/><path d="M6.5 11.5V6.2L12 3.5l5.5 2.7v5.3L12 14.2z" class="t"/><path d="M6.5 6.2 12 8.9l5.5-2.7M12 8.9v5.3"/>')
I('pocket','<path d="M3 9.5 12 5l9 4.5v6L12 20.5 3 15.5z"/><path d="M7 10.6 12 8.1l5 2.5-5 2.5z" class="d"/><path d="M7 10.6v3M12 13.1v3M17 10.6v3" class="d"/>')
I('hole','<path d="'+BOXO+'"/><ellipse cx="12" cy="11.8" rx="3.7" ry="2" class="d"/><path d="M8.3 11.8v3.4M15.7 11.8v3.4" class="d"/>')
I('revolve','<path d="M12 3v18" class="d"/><path d="M12 6h7v12h-7z" class="t"/><path d="M12 6a7 2.4 0 0 0-7 0v12a7 2.4 0 0 0 7 0" class="d"/>')
I('groove','<path d="M12 3v18" class="d"/><path d="M12 5h7v14h-7z"/><path d="M12 9h4v6h-4z" class="d"/><path d="M12 5a7 2.4 0 0 0-7 0v14a7 2.4 0 0 0 7 0" class="d"/>')
LOFT='<path d="M3 17 12 21.5 21 17 12 12.5z"/><path d="M3 17 8 8.5M21 17 16 8.5M12 21.5V10.5"/><path d="M8 8.5l4-2 4 2-4 2z"/>'
I('a_loft',LOFT.replace('<path d="M8 8.5l4-2 4 2-4 2z"/>','<path d="M8 8.5l4-2 4 2-4 2z" class="t"/>'))
I('s_loft',LOFT.replace('<path d="M3 17 12 21.5 21 17 12 12.5z"/>','<path d="M3 17 12 21.5 21 17 12 12.5z"/>').replace('<path d="M3 17 8 8.5M21 17 16 8.5M12 21.5V10.5"/>','<path d="M3 17 8 8.5M21 17 16 8.5M12 21.5V10.5" class="d"/>').replace('<path d="M8 8.5l4-2 4 2-4 2z"/>','<path d="M8 8.5l4-2 4 2-4 2z" class="d"/>'))
PIPE='<path d="M3.5 18c0-7 7-3.5 9-9 .8-2.3 2.6-3.5 5-3.5"/><path d="M7.5 20.5c0-6.5 7-3 9-9 .5-1.5 1.8-2.3 4-2.7"/>'
I('a_pipe',PIPE+'<path d="M17.5 5.5 20.5 8.8" /><path d="M3.5 18l4 2.5" class="t"/>'.replace('class="t"',''))
I('s_pipe','<g class="d">'+PIPE+'</g><path d="M17.5 5.5l3 3.3M3.5 18l4 2.5"/>')
HEL='<path d="M5 5.5c0 2 14 2 14 4M5 9.5c0 2 14 2 14 4M5 13.5c0 2 14 2 14 4M5 17.5c0 1.2 7 2 14 2"/>'
I('a_helix',HEL+'<ellipse cx="12" cy="4.6" rx="7" ry="1.6" class="t"/>')
I('s_helix','<g class="d">'+HEL+'</g><ellipse cx="12" cy="4.6" rx="7" ry="1.6"/>')
I('a_prim','<circle cx="12" cy="12" r="7.5" class="t"/><path d="M4.5 12a7.5 2.6 0 0 0 15 0"/>')
I('s_prim','<circle cx="12" cy="12" r="7.5" class="d"/><path d="M4.5 12a7.5 2.6 0 0 0 15 0" class="d"/><path d="M12 12v0"/>')
I('boolean','<circle cx="9" cy="12" r="5.8"/><circle cx="15" cy="12" r="5.8"/><path d="M12 7.3a5.8 5.8 0 0 1 0 9.4 5.8 5.8 0 0 1 0-9.4z" class="t"/>')
I('dome','<path d="M3 16.5 12 21l9-4.5v-2.2L12 18.8 3 14.3z"/><path d="M6.5 14.5c0-8 11-8 11 0-3 2-8 2-11 0z" class="t"/>')
I('rib','<path d="M3 17 12 21.5 21 17 12 12.5z"/><path d="M8 14.5 16 10.5V4.5L8 8.5z" class="t"/>')
I('indent','<path d="'+BOXO+'" transform="translate(0 2)"/><path d="M12 2.5v7M9.3 7.2 12 9.8l2.7-2.6"/><path d="M8.5 13.2l3.5 1.8 3.5-1.8" class="d"/>')
I('boundary','<path d="M3.5 8C8 5.5 16 5.5 20.5 8v9C16 14.5 8 14.5 3.5 17z" class="t"/><circle cx="3.5" cy="8" r="1.3" class="k"/><circle cx="20.5" cy="8" r="1.3" class="k"/><circle cx="3.5" cy="17" r="1.3" class="k"/><circle cx="20.5" cy="17" r="1.3" class="k"/>')
I('fillet','<path d="M4 4h16v9a7 7 0 0 1-7 7H4z"/><path d="M20 13v7h-7a7 7 0 0 0 7-7z" class="t"/>')
I('chamfer','<path d="M4 4h16v8l-8 8H4z"/><path d="M20 12v8h-8z" class="t"/><path d="M20 12l-8 8"/>')
I('draft','<path d="M6 20 9.5 4h5L11 20z" class="t"/><path d="M6 20V4" class="d"/><path d="M3 20h18"/>')
I('thickness','<path d="M4 8.5 12 5l8 3.5v7L12 19l-8-3.5z"/><path d="M7.2 10 12 7.9l4.8 2.1v4.3L12 16.4l-4.8-2.1z" class="t"/>')
I('mirror','<path d="M12 3v18" class="d"/><path d="M4.5 7.5l5.5 4.5-5.5 4.5z" class="t"/><path d="M19.5 7.5 14 12l5.5 4.5z"/>')
I('linear','<rect x="3" y="7" width="5.5" height="7" class="t"/><rect x="10.2" y="7" width="5.5" height="7"/><rect x="17.4" y="7" width="3.6" height="7" class="d"/><path d="M3 18.5h15M15.5 16.2l2.5 2.3-2.5 2.3"/>')
I('polar','<circle cx="12" cy="12.5" r="7.2" class="d"/><circle cx="12" cy="5.3" r="2.3" class="t"/><circle cx="18.2" cy="16.1" r="2.3"/><circle cx="5.8" cy="16.1" r="2.3"/>')
I('multi','<rect x="3.5" y="3.5" width="7" height="7" class="t"/><rect x="13.5" y="3.5" width="7" height="7"/><rect x="3.5" y="13.5" width="7" height="7"/><rect x="13.5" y="13.5" width="7" height="7" class="d"/>')
# sketch
I('line','<path d="M5 19 19 5"/><circle cx="5" cy="19" r="1.7" class="k"/><circle cx="19" cy="5" r="1.7" class="k"/>')
I('polyline','<path d="M4 17l5-8 5 6 6-9"/><circle cx="4" cy="17" r="1.5" class="k"/><circle cx="20" cy="6" r="1.5" class="k"/>')
I('arc','<path d="M5 18a11 11 0 0 1 14-12"/><circle cx="5" cy="18" r="1.6" class="k"/><circle cx="19" cy="6" r="1.6" class="k"/>')
I('circle','<circle cx="12" cy="12" r="7.5"/><circle cx="12" cy="12" r="1.5" class="k"/>')
I('rect','<rect x="4.5" y="6.5" width="15" height="11"/><circle cx="4.5" cy="6.5" r="1.4" class="k"/><circle cx="19.5" cy="17.5" r="1.4" class="k"/>')
I('slot','<rect x="3.5" y="8.5" width="17" height="7" rx="3.5"/>')
I('polygon','<path d="M12 3.8l7 4v8.4l-7 4-7-4V7.8z"/><circle cx="12" cy="12" r="1.3" class="k"/>')
I('bspline','<path d="M4 17c3-12 6 2 9-5s5-4 7-6"/><path d="M4 17l4-9 5 9 7-11" class="d"/>')
I('text','<path d="M6 6.5h12M12 6.5V19M9.5 19h5"/>')
I('trim','<path d="M12 4v16M4 12h5"/><path d="M13.5 12H20" class="d"/><circle cx="12" cy="12" r="1.5" class="k"/>')
I('extend','<path d="M4 12h8"/><path d="M12 12h6" class="d"/><path d="M20 5v14"/><path d="M15.5 9l2.7 3-2.7 3"/>')
I('sfillet','<path d="M5 4v9a5 5 0 0 0 5 5h9"/><path d="M5 18h5" class="d"/>')
I('dimension','<path d="M4 5v14M20 5v14M4 12h16"/><path d="M7.5 9.8 4 12l3.5 2.2M16.5 9.8 20 12l-3.5 2.2"/>')
I('coincident','<circle cx="12" cy="12" r="2.5" class="k"/><circle cx="12" cy="12" r="6.8"/>')
I('hv','<path d="M3.5 8h10"/><path d="M18 9v11"/><circle cx="18" cy="6" r="1.5" class="k"/>')
I('parallel','<path d="M5 17 13 5M11 19 19 7"/>')
I('perp','<path d="M5 19V5M5 19h14"/><path d="M5 14.5h4.5V19"/>')
I('tangent','<circle cx="12" cy="13.5" r="5.5"/><path d="M3 19h18"/>')
I('equal','<path d="M6 9h12M6 15h12"/>')
I('symmetric','<path d="M12 3v18" class="d"/><circle cx="6.5" cy="12" r="2" class="k"/><circle cx="17.5" cy="12" r="2" class="k"/><path d="M9 12h6"/>')
I('block','<rect x="5.5" y="11" width="13" height="9" rx="2" class="t"/><path d="M8.5 11V8a3.5 3.5 0 0 1 7 0v3"/>')
I('check','<path d="M5 12.5l4.5 4.5L19 7"/>')
# chrome
I('tree','<path d="M5 5h6v4H5zM13 10h6v4h-6zM13 16h6v4h-6z"/><path d="M8 9v9h5M8 12h5"/>')
I('props','<path d="M4 7h16M4 12h16M4 17h16"/><circle cx="9" cy="7" r="2" class="t"/><circle cx="15" cy="12" r="2" class="t"/><circle cx="8" cy="17" r="2" class="t"/>')
I('tasks','<path d="M4.5 6.5 6 8l2.5-3M4.5 12.5 6 14l2.5-3M4.5 18.5 6 20l2.5-3"/><path d="M12 7h8M12 13h8M12 19h8"/>')
I('console','<rect x="3.5" y="5" width="17" height="14" rx="3"/><path d="M7.5 10l3 2.2-3 2.2M13 15h4"/>')
I('report','<path d="M6 4h12v16H6z"/><path d="M9 8.5h6M9 12h6M9 15.5h3.5"/>')
I('cog','<circle cx="12" cy="12" r="3"/><path d="M12 3.5v3M12 17.5v3M3.5 12h3M17.5 12h3M6 6l2 2M16 16l2 2M6 18l2-2M16 8l2-2"/>')
I('eye','<path d="M3 12c2.5-4.5 6-6.5 9-6.5s6.5 2 9 6.5c-2.5 4.5-6 6.5-9 6.5S5.5 16.5 3 12z"/><circle cx="12" cy="12" r="2.6" class="t"/>')
I('eyeoff','<path d="M3 12c2.5-4.5 6-6.5 9-6.5s6.5 2 9 6.5c-2.5 4.5-6 6.5-9 6.5S5.5 16.5 3 12z" class="d"/>')
I('chev','<path d="M9 6l6 6-6 6"/>')
I('chevd','<path d="M6 9l6 6 6-6"/>')
I('dots','<circle cx="5.5" cy="12" r="1.4" class="k"/><circle cx="12" cy="12" r="1.4" class="k"/><circle cx="18.5" cy="12" r="1.4" class="k"/>')
I('fx','<path d="M9 5.5c-2 0-2.5 1.2-2.7 3.5L5.5 19M4 11.5h6"/><path d="M12.5 12l7 7M19.5 12l-7 7"/>')
I('docs','<path d="M5 5h14v14H5z"/><path d="M5 9.5h14" class="t"/>')
I('body','<path d="M12 3.5 19.5 7.7v8.6L12 20.5 4.5 16.3V7.7z" class="t"/><path d="M4.5 7.7 12 12l7.5-4.3M12 12v8.5"/>')
I('origin','<path d="M12 12V4M12 12l-6.5 4M12 12l6.5 4"/><circle cx="12" cy="12" r="1.6" class="k"/>')
I('sketchnode','<path d="M4 15 10 11.5l10 5-6 3z" class="t"/>')

# --- icons drawn for this project in the same language (not part of the first 66) ---
I('part','<path d="M12 3.5 19.5 7.7v8.6L12 20.5 4.5 16.3V7.7z"/><path d="M4.5 7.7 12 12l7.5-4.3M12 12v8.5"/><path d="M4.5 7.7 12 3.5l7.5 4.2L12 12z" class="t"/>')
I('folder','<path d="M3.5 6.5h6l2 2.5h9v9.5h-17z" class="t"/><path d="M3.5 9h17"/>')
I('link','<rect x="3" y="9" width="11" height="6.5" rx="3.25"/><rect x="10" y="8.5" width="11" height="6.5" rx="3.25" class="t"/>')
I('linkgroup','<rect x="3" y="4" width="11" height="6" rx="3"/><rect x="10" y="3.5" width="11" height="6" rx="3" class="t"/><rect x="3" y="14" width="11" height="6" rx="3"/><rect x="10" y="13.5" width="11" height="6" rx="3" class="t"/>')
I('varset','<path d="M8.5 4.5c-2 0-3 1-3 3v2c0 1.5-.8 2.5-2 2.5 1.2 0 2 1 2 2.5v2c0 2 1 3 3 3M15.5 4.5c2 0 3 1 3 3v2c0 1.5.8 2.5 2 2.5-1.2 0-2 1-2 2.5v2c0 2-1 3-3 3"/><circle cx="12" cy="12" r="2.4" class="t"/>')
I('whatsthis','<path d="M4.5 4.5v13l3.4-3.2 2.4 5 2.1-1-2.4-4.9h4.6z" class="t"/><path d="M15.5 4.8a2.4 2.4 0 1 1 3.4 2.2c-.8.4-1.1.9-1.1 1.7"/><circle cx="17.8" cy="11.2" r=".9" class="k"/>')
I('mass','<path d="M7.5 9h9l3.5 10.5H4z" class="t"/><circle cx="12" cy="5.8" r="2.3"/>')
I('axis','<path d="M5 19 19 5"/><path d="M12.5 5H19v6.5"/><circle cx="5" cy="19" r="1.7" class="k"/>')
I('plane','<path d="M3.5 17 7.5 7h13l-4 10z" class="t"/>')
I('point','<circle cx="12" cy="12" r="2.3" class="k"/><path d="M12 4.5v3.2M12 16.3v3.2M4.5 12h3.2M16.3 12h3.2"/>')
I('document','<path d="M6 3.5h8l4 4V20.5H6z"/><path d="M14 3.5v4h4"/><path d="M6 14h12v6.5H6z" class="t"/>')
I('pathpattern','<path d="M3.5 18c3-9 9 2 17-10"/><rect x="3.5" y="15" width="4.5" height="4.5" class="t"/><rect x="9.5" y="9.5" width="4.5" height="4.5"/><rect x="16" y="4.5" width="4.5" height="4.5" class="d"/>')
I('pointpattern','<circle cx="7" cy="7" r="2.6" class="t"/><circle cx="17" cy="7" r="2.6"/><circle cx="7" cy="17" r="2.6"/><circle cx="17" cy="17" r="2.6" class="d"/>')
I('defeature','<path d="M4 4h10M4 4v16h16V10"/><path d="M14 4h6v6z" class="d"/><path d="M12 12l3.5 3.5M12 15.5 15.5 12"/>')
I('external','<circle cx="9" cy="14" r="5.5" class="d"/><path d="M13 10l6-6M14 4h5v5"/>')
I('intersect','<circle cx="9.5" cy="12" r="6" class="d"/><circle cx="14.5" cy="12" r="6" class="d"/><circle cx="12" cy="12" r="0" class="k"/><circle cx="12" cy="6.4" r="1.4" class="k"/><circle cx="12" cy="17.6" r="1.4" class="k"/>')
I('offset','<rect x="3.5" y="5" width="17" height="14" rx="3"/><rect x="8" y="9" width="8" height="6" rx="1.5" class="d"/>')
I('spoint','<circle cx="12" cy="12" r="2.6" class="k"/>')
I('square','<rect x="5.5" y="5.5" width="13" height="13"/><circle cx="5.5" cy="5.5" r="1.4" class="k"/><circle cx="18.5" cy="18.5" r="1.4" class="k"/>')
I('triangle','<path d="M12 4.5 20 19H4z"/><circle cx="12" cy="4.5" r="1.4" class="k"/>')
I('schamfer','<path d="M5 4v10l6 6h9"/><path d="M5 14l6 6" class="d"/>')
I('ellipse','<ellipse cx="12" cy="12" rx="9" ry="5.5"/><circle cx="12" cy="12" r="1.4" class="k"/>')
I('ellipse3','<ellipse cx="12" cy="12" rx="9" ry="5.5"/><circle cx="3" cy="12" r="1.4" class="k"/><circle cx="21" cy="12" r="1.4" class="k"/><circle cx="12" cy="6.5" r="1.4" class="k"/>')
I('chor','<path d="M3.5 12h17"/><circle cx="3.5" cy="12" r="1.6" class="k"/><circle cx="20.5" cy="12" r="1.6" class="k"/><path d="M9 7.5h6M9 16.5h6" class="d"/>')
I('cver','<path d="M12 3.5v17"/><circle cx="12" cy="3.5" r="1.6" class="k"/><circle cx="12" cy="20.5" r="1.6" class="k"/><path d="M7.5 9v6M16.5 9v6" class="d"/>')
I('dimv','<path d="M5 4h14M5 20h14M12 4v16"/><path d="M9.8 7.5 12 4l2.2 3.5M9.8 16.5 12 20l2.2-3.5"/>')
I('radius','<circle cx="12" cy="12" r="8"/><path d="M12 12l5.7-5.7"/><circle cx="12" cy="12" r="1.5" class="k"/>')
I('diameter','<circle cx="12" cy="12" r="8"/><path d="M5.5 17.5 18.5 6.5"/>')
I('angle','<path d="M4 19h16M4 19 17 7"/><path d="M11 19a7 7 0 0 0-2.5-5.3"/>')
I('pointon','<path d="M4 18 20 6"/><circle cx="12" cy="12" r="1.7" class="k"/><circle cx="12" cy="12" r="5"/>')

# --- more glyphs: gears, multibody, twist, draw styles, sketch element list ---
HEXO='M12 4 20 8.5v7L12 20l-8-4.5v-7z'
I('gear','<circle cx="12" cy="12" r="3" class="t"/><path d="M12 3.5l1.6 2.6 3-.9.4 3.1 3 .9-1.4 2.8 1.4 2.8-3 .9-.4 3.1-3-.9-1.6 2.6-1.6-2.6-3 .9-.4-3.1-3-.9L5 12 3.6 9.2l3-.9.4-3.1 3 .9z"/>')
I('sprocket','<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2.4" class="t"/><circle cx="12" cy="3.8" r="1.4" class="k"/><circle cx="19.1" cy="7.9" r="1.4" class="k"/><circle cx="19.1" cy="16.1" r="1.4" class="k"/><circle cx="12" cy="20.2" r="1.4" class="k"/><circle cx="4.9" cy="16.1" r="1.4" class="k"/><circle cx="4.9" cy="7.9" r="1.4" class="k"/>')
I('bodiesfolder','<path d="M3.5 6.5h6l2 2.5h9v9.5h-17z"/><path d="M12 10.5l3.5 2v4L12 18.5l-3.5-2v-4z" class="t"/>')
I('intonewpart','<path d="M12 10l7 3.5v5L12 22l-7-3.5v-5z" class="t"/><path d="M12 2.5v8M9 7.5l3 3 3-3"/>')
I('mbsplit','<path d="M12 3.5 19.5 7.7V11H4.5V7.7z" class="t"/><path d="M4.5 13.5H19.5v2.8L12 20.5l-7.5-4.2z"/><path d="M3 12.2h18" class="d"/>')
I('piece2body','<path d="M3.5 10l4-2 4 2v4.5l-4 2-4-2z" class="t"/><path d="M12.5 12.3h3M14.3 10.6l1.7 1.7-1.7 1.7"/><path d="M17.5 8l3 1.7v4.6l-3 1.7-3-1.7V9.7z" class="d"/>')
TWIST='<path d="M7 3.5c0 5 10 5 10 8.5s-10 3.5-10 8.5"/><path d="M17 3.5c0 5-10 5-10 8.5s10 3.5 10 8.5"%s/>'
I('twist',TWIST%' class="t"')
I('s_twist','<g class="d">'+TWIST%''+'</g>')
I('s_boundary','<path d="M3.5 8C8 5.5 16 5.5 20.5 8v9C16 14.5 8 14.5 3.5 17z" class="d"/><circle cx="3.5" cy="8" r="1.3" class="k"/><circle cx="20.5" cy="8" r="1.3" class="k"/><circle cx="3.5" cy="17" r="1.3" class="k"/><circle cx="20.5" cy="17" r="1.3" class="k"/>')
I('shaft','<path d="M3.5 9.5h4v-3h9v3h4v5h-4v3h-9v-3h-4z" class="t"/>')
I('ds_asis','<path d="'+HEXO+'"/><path d="M12 4 20 8.5 12 13 4 8.5z" class="t"/>')
I('ds_flat','<path d="'+HEXO+'" class="t"/><path d="M12 13v7M4 8.5 12 13l8-4.5"/>')
I('ds_shaded','<path d="'+HEXO+'" class="t" stroke="none"/>')
I('ds_wire','<path d="'+HEXO+'"/><path d="M12 13v7M4 8.5 12 13l8-4.5"/><path d="M12 4v9" />')
I('ds_nosh','<path d="'+HEXO+'"/><path d="M12 13v7M4 8.5 12 13l8-4.5"/>')
I('ds_points','<circle cx="12" cy="4" r="1.5" class="k"/><circle cx="20" cy="8.5" r="1.5" class="k"/><circle cx="20" cy="15.5" r="1.5" class="k"/><circle cx="12" cy="20" r="1.5" class="k"/><circle cx="4" cy="15.5" r="1.5" class="k"/><circle cx="4" cy="8.5" r="1.5" class="k"/><circle cx="12" cy="13" r="1.5" class="k"/>')
I('align','<path d="M3.5 17 9 14l9 4.6-5.5 3z" class="t"/><path d="M12 3.5v9M8.8 9.5l3.2 3.2 3.2-3.2"/>')
I('constr','<path d="M4.5 19.5 19.5 4.5" class="d"/><circle cx="4.5" cy="19.5" r="1.7" class="k"/><circle cx="19.5" cy="4.5" r="1.7" class="k"/>')
I('toggleactive','<path d="M5 12.5l4.5 4.5L19 7"/><rect x="3.5" y="3.5" width="17" height="17" rx="3.5" class="d"/>')
# sketch element list: the curve in dashes, the picked part solid or marked with a dot
CURVES={
 'Line':('<path d="M5 19 19 5"%s/>',{'start':(5,19),'end':(19,5),'mid':(12,12)}),
 'Arc':('<path d="M5 18a11 11 0 0 1 14-12"%s/>',{'start':(5,18),'end':(19,6),'mid':(10,9.5)}),
 'Circle':('<circle cx="12" cy="12" r="7.5"%s/>',{'mid':(12,12),'start':(19.5,12),'end':(19.5,12)}),
 'BSpline':('<path d="M4 17c3-12 6 2 9-5s5-4 7-6"%s/>',{'start':(4,17),'end':(20,6),'mid':(12,11)}),
 'Ellipse':('<ellipse cx="12" cy="12" rx="9" ry="5.5"%s/>',{'mid':(12,12),'f1':(7,12),'f2':(17,12),'start':(21,12),'end':(21,12)}),
 'Elliptical_Arc':('<path d="M4 17a9 6 0 0 1 16-8"%s/>',{'start':(4,17),'end':(20,9),'mid':(12,12.5)}),
 'Hyperbolic_Arc':('<path d="M5 4c1 9 5 13 14 15"%s/>',{'start':(5,4),'end':(19,19),'mid':(8,16)}),
 'Point':('<path d="M12 12h0"%s/>',{'start':(12,12),'mid':(12,12)}),
 'Text':('<path d="M6 6.5h12M12 6.5V19"%s/>',{'start':(6,6.5),'end':(18,6.5),'mid':(12,12)}),
 'Parabolic_Arc':('<path d="M5 5c1 14 13 14 14 0"%s/>',{'start':(5,5),'end':(19,5),'mid':(12,17)}),
}
ELEMENTS={}
def element(name):
    n=name[len('Sketcher_Element_'):]
    fam=None
    for k in sorted(CURVES,key=len,reverse=True):
        if n.startswith(k): fam=k; break
    if fam is None: return None
    path,pts=CURVES[fam]
    rest=n[len(fam):].lower()
    if 'edge' in rest or rest=='_all' or rest in ('',):
        return path%''
    if 'axis' in rest:
        ax='<path d="M3 12h18"/>' if 'major' in rest else '<path d="M12 6.5v11"/>'
        return path%' class="d"'+ax
    key='mid'
    if 'start' in rest: key='start'
    elif 'end' in rest: key='end'
    elif 'focus1' in rest: key='f1'
    elif 'focus2' in rest: key='f2'
    x,y=pts.get(key,(12,12))
    return path%' class="d"'+'<circle cx="%s" cy="%s" r="2.3" class="k"/>'%(x,y)


# --- FreeCAD pixmap names that use each drawing ---
NAMES = {
    # standard toolbar
    "new": ["document-new"], "open": ["document-open"], "save": ["document-save"],
    "undo": ["edit-undo"], "redo": ["edit-redo"], "recompute": ["view-refresh"],
    # view toolbar
    "fitall": ["zoom-all"], "fitsel": ["zoom-selection"], "iso": ["view-axonometric"],
    "front": ["view-front"], "drawstyle": ["DrawStyleHiddenLine"], "section": ["Std_ToggleClipPlane"],
    "measure": ["umf-measurement"],
    # Part Design: helpers
    "newbody": ["PartDesign_Body"], "newsketch": ["Sketcher_NewSketch"],
    "editsketch": ["Sketcher_EditSketch"], "datum": ["PartDesign_Plane"],
    "binder": ["PartDesign_ShapeBinder", "PartDesign_SubShapeBinder"],
    "clone": ["PartDesign_Clone"],
    # additive
    "pad": ["PartDesign_Pad"], "revolve": ["PartDesign_Revolution"],
    "a_loft": ["PartDesign_AdditiveLoft"], "a_pipe": ["PartDesign_AdditivePipe"],
    "a_helix": ["PartDesign_AdditiveHelix"],
    "a_prim": ["PartDesign_Additive" + n for n in
               ("Box", "Cylinder", "Sphere", "Cone", "Ellipsoid", "Torus", "Prism", "Wedge")],
    # subtractive
    "pocket": ["PartDesign_Pocket"], "hole": ["PartDesign_Hole"], "groove": ["PartDesign_Groove"],
    "s_loft": ["PartDesign_SubtractiveLoft"], "s_pipe": ["PartDesign_SubtractivePipe"],
    "s_helix": ["PartDesign_SubtractiveHelix"],
    "s_prim": ["PartDesign_Subtractive" + n for n in
               ("Box", "Cylinder", "Sphere", "Cone", "Ellipsoid", "Torus", "Prism", "Wedge")],
    # more, dress-up, transform
    "boolean": ["PartDesign_Boolean"], "dome": ["PartDesign_Dome"], "rib": ["PartDesign_Rib"],
    "indent": ["PartDesign_Indent"], "boundary": ["PartDesign_Boundary"],
    "fillet": ["PartDesign_Fillet"], "chamfer": ["PartDesign_Chamfer"],
    "draft": ["PartDesign_Draft"], "thickness": ["PartDesign_Thickness"],
    "mirror": ["PartDesign_Mirrored"], "linear": ["PartDesign_LinearPattern"],
    "polar": ["PartDesign_PolarPattern"], "multi": ["PartDesign_MultiTransform"],
    # sketch geometry
    "line": ["Sketcher_CreateLine"], "polyline": ["Sketcher_CreatePolyline"],
    "arc": ["Sketcher_CreateArc", "Sketcher_Create3PointArc"],
    "circle": ["Sketcher_CreateCircle", "Sketcher_Create3PointCircle"],
    "rect": ["Sketcher_CreateRectangle", "Sketcher_CreateRectangle_Center"],
    "slot": ["Sketcher_CreateSlot", "Sketcher_CreateOblong"],
    "polygon": ["Sketcher_CreateRegularPolygon", "Sketcher_CreatePentagon",
                "Sketcher_CreateHexagon", "Sketcher_CreateHeptagon", "Sketcher_CreateOctagon"],
    "bspline": ["Sketcher_CreateBSpline"], "text": ["Sketcher_CreateText"],
    "trim": ["Sketcher_Trimming"], "extend": ["Sketcher_Extend"],
    "sfillet": ["Sketcher_CreateFillet"],
    # sketch constraints
    "dimension": ["Constraint_Dimension"],
    "coincident": ["Constraint_Coincident", "Constraint_PointOnPoint"],
    "hv": ["Constraint_HorVer"], "parallel": ["Constraint_Parallel"],
    "perp": ["Constraint_Perpendicular"], "tangent": ["Constraint_Tangent"],
    "equal": ["Constraint_EqualLength"], "symmetric": ["Constraint_Symmetric"],
    "block": ["Constraint_Block"],
    "check": ["Sketcher_LeaveSketch"],
    # tree
    "sketchnode": ["Sketcher_Sketch"],
    # workbench, structure, help and datum glyphs
    "body": ["PartDesignWorkbench"], "editsketch_wb": ["SketcherWorkbench"],
    "part": ["Geofeaturegroup"], "folder": ["folder"], "link": ["Link"], "linkgroup": ["LinkGroup"],
    "varset": ["VarSet"], "whatsthis": ["WhatsThis"], "mass": ["MassPropertiesIcon"],
    "axis": ["Std_Axis"], "plane": ["Std_Plane"], "point": ["Std_Point", "PartDesign_Point"],
    "document": ["Document"], "origin": ["Std_CoordinateSystem", "PartDesign_CoordinateSystem"],
    "dline": ["PartDesign_Line"],
    # remaining patterns and features
    "polar_c": ["PartDesign_CircularPattern"], "pathpattern": ["PartDesign_PathPattern"],
    "pointpattern": ["PartDesign_PointPattern"], "defeature": ["PartDesign_Defeaturing"],
    # more sketch tools
    "external": ["Sketcher_Projection"], "intersect": ["Sketcher_Intersection"],
    "offset": ["Sketcher_Offset"], "section_s": ["Sketcher_ViewSection"],
    "spoint": ["Sketcher_CreatePoint"], "square": ["Sketcher_CreateSquare"],
    "triangle": ["Sketcher_CreateTriangle"], "schamfer": ["Sketcher_CreateChamfer"],
    "ellipse": ["Sketcher_CreateEllipseByCenter"], "ellipse3": ["Sketcher_CreateEllipse_3points"],
    # more constraints
    "chor": ["Constraint_Horizontal"], "cver": ["Constraint_Vertical"],
    "dimension_h": ["Constraint_HorizontalDistance", "Constraint_Length"],
    "dimv": ["Constraint_VerticalDistance"], "radius": ["Constraint_Radius", "Constraint_Radiam"],
    "diameter": ["Constraint_Diameter"], "angle": ["Constraint_InternalAngle"],
    "block_l": ["Constraint_Lock"], "pointon": ["Constraint_PointOnObject"],
    # gears, multibody, twist, draw styles, view and toggles
    "gear": ["PartDesign_InvoluteGear"], "sprocket": ["PartDesign_Sprocket"],
    "bodiesfolder": ["PartDesign_BodiesFolder"], "intonewpart": ["PartDesign_InsertIntoNewPart"],
    "mbsplit": ["PartDesign_MultibodySplit"], "piece2body": ["PartDesign_PieceToBody"],
    "twist": ["PartDesign_TwistSweep"], "s_twist": ["PartDesign_SubtractiveTwistSweep"],
    "s_boundary": ["PartDesign_SubtractiveBoundary"], "shaft": ["PartDesign_WizardShaft"],
    "ds_asis": ["DrawStyleAsIs"], "ds_flat": ["DrawStyleFlatLines"], "ds_shaded": ["DrawStyleShaded"],
    "ds_wire": ["DrawStyleWireFrame"], "ds_nosh": ["DrawStyleNoShading"],
    "ds_points": ["DrawStylePoints"], "align": ["align-to-selection"],
    "constr": ["Sketcher_ToggleConstruction"], "toggleactive": ["Sketcher_ToggleActiveConstraint"],
}

# drawings that reuse another drawing under a second key
ALIAS = {"editsketch_wb": "editsketch", "polar_c": "polar", "section_s": "section",
         "dimension_h": "dimension", "block_l": "block"}
for _key, _target in ALIAS.items():
    ICONS[_key] = ICONS[_target]
ICONS["dline"] = ICONS["line"]

ELEMENT_NAMES = ["Sketcher_Element_" + n for n in ['Arc_Edge', 'Arc_EndPoint', 'Arc_MidPoint', 'Arc_StartingPoint', 'BSpline_Edge', 'BSpline_EndPoint', 'BSpline_StartPoint', 'Circle_Edge', 'Circle_MidPoint', 'Ellipse_All', 'Ellipse_CentrePoint', 'Ellipse_Edge_1', 'Ellipse_Edge_2', 'Ellipse_Focus1', 'Ellipse_Focus2', 'Ellipse_MajorAxis', 'Ellipse_MinorAxis', 'Elliptical_Arc_Centre_Point', 'Elliptical_Arc_Edge', 'Elliptical_Arc_End_Point', 'Elliptical_Arc_Start_Point', 'Hyperbolic_Arc_Centre_Point', 'Hyperbolic_Arc_Edge', 'Hyperbolic_Arc_End_Point', 'Hyperbolic_Arc_Start_Point', 'Line_Edge', 'Line_EndPoint', 'Line_StartingPoint', 'Parabolic_Arc_Centre_Point', 'Parabolic_Arc_Edge', 'Parabolic_Arc_End_Point', 'Parabolic_Arc_Start_Point', 'Point_StartingPoint', 'Text_EndPoint', 'Text_StartPoint']]

ATTRS = {
    "t": f'fill="{TINT}" fill-opacity="0.22"',
    "d": 'fill="none" stroke-dasharray="2.2 2.4"',
    "k": f'fill="{INK}" stroke="none"',
}
SHAPE = re.compile(r'<(path|rect|circle|ellipse)\b([^>]*?)\s*/>')


def shape(match, inherited):
    tag, body = match.group(1), match.group(2)
    cls = re.search(r'\sclass="(\w)"', body)
    body = re.sub(r'\sclass="\w"', "", body)
    key = cls.group(1) if cls else inherited
    extra = " " + ATTRS[key] if key else ""
    return f"<{tag}{body}{extra}/>"


def convert(fragment):
    def group(m):
        inner = SHAPE.sub(lambda s: shape(s, m.group(1)), m.group(2))
        return inner
    # <g class="d">...</g> carries its style to the children
    fragment = re.sub(r'<g class="(\w)">(.*?)</g>', group, fragment)
    return SHAPE.sub(lambda s: shape(s, None), fragment)


def svg(name):
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
        f'fill="none" stroke="{INK}" stroke-width="1.5" stroke-linecap="round" '
        f'stroke-linejoin="round">{convert(ICONS[name])}</svg>\n'
    )


def main():
    default = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Gui", "Stylesheets",
                           "icons_open_sky")
    out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else default)
    os.makedirs(out, exist_ok=True)
    count = 0
    for name, pixmaps in NAMES.items():
        text = svg(name)
        for pixmap in pixmaps:
            with open(os.path.join(out, pixmap + ".svg"), "w", encoding="utf-8") as f:
                f.write(text)
            count += 1
    import glob
    elems = 0
    for name in ELEMENT_NAMES:
        body = element(name)
        if body:
            ICONS[name] = body
            with open(os.path.join(out, name + ".svg"), "w", encoding="utf-8") as f:
                f.write(svg(name))
            elems += 1
    print(f"{elems} sketch element icons")
    print(f"{len(NAMES)} drawings, {count} files in {out}")


if __name__ == "__main__":
    main()
