"""Live, configurable part of the charging screen: everything that depends on the charge level is a native Fusion node.

The baked PNG sequence (assets/charging_screen_anim.py --layer base) has no percent in it. The settings node ChargeSettings has two
sliders in the Inspector (User controls): Percent (0-100) and TimeMinutes (-1 = derive from the percent). Everything below reads them:
  PctText   Text+  = "<Percent>%"
  TimeText  Text+  = "H h MM min until full"
  ArcMask   EllipseMask (ring outline, WriteLength = Percent / 100)  -> ArcColor (green)      [progress arc]
  BattMask  RectangleMask (battery fill width = 62 * Percent / 100)  -> BattColor (green)
One slider moves the number, the arc and the battery together; a different level per video = one number.
(Reading the text back by expression does NOT work in Fusion: Text1.StyledText is an object inside expressions. Numbers are the source.)
The nodes are built on a 1208 x 2340 canvas (the geometry of the baked layer) and stretched to the 3840 x 2160 overlay space with
DynXf (Transform Size/Aspect), exactly like the PNGs were stretched, so they sit where the baked version drew them.
Final node: ChargeStretched (3840 x 2160, alpha). Pure text generation, no Resolve import.

Config per clip (job json "charge"): {"percent": 63, "time_minutes": 118} (time_minutes optional); defaults below.
"""
GREEN = (0.169, 0.890, 0.561)
TEXT_TIME = (0.435, 0.514, 0.600)
W, H = 1208, 2340            # canvas of the baked layer (charging_screen_anim.py defaults)
OW, OH = 3840, 2160          # overlay space
CX, CY, R, RING = W / 2, 980.0, 310.0, 34.0
PCT_Y, PCT_SIZE = 1560.0, 200.0
TIME_Y, TIME_SIZE = 1880.0, 52.0
BX, BY = W - 180, 76         # battery outline origin in the baked layer
TEXT_SCALE = 1.67    # calibration: Text+ Size renders ~0.6 of the cairo font size at the same number (measured on 'NN%' and the time line)
GAMMA = 1.73         # measured: a colour c typed into a Fusion Background/Text+ input comes out as c ** (1 / 1.73) after Resolve colour handling; c ** 1.73 reproduces the baked green (BGR 43,226,142)


def lin(c):
    return c ** GAMMA
PCT_EXPR = "ChargeSettings.Percent"
TIME_EXPR = ("(function(m) return string.format('%d h %02d min until full', math.floor(m / 60), m % 60) end)"
             "((ChargeSettings.TimeMinutes >= 0) and ChargeSettings.TimeMinutes or math.floor((100 - ChargeSettings.Percent) * 3.2 + 0.5))")


def default_time_text(percent):
    """Minutes to full: 78 % -> 1 h 11 min in the original animation (about 3.2 min per percent)."""
    total = max(1, int(round((100 - percent) * 3.2)))
    return f"{total // 60} h {total % 60:02d} min until full"


EXPRESSIONS = True   # False: static values only (debugging)


def _inp(name, value, expr=None):
    if expr and EXPRESSIONS:
        return f"\t\t\t\t{name} = Input {{ Value = {value}, Expression = \"{expr}\", }},\n"
    return f"\t\t\t\t{name} = Input {{ Value = {value}, }},\n"


def _bg(name, rgba, w=None, h=None, mask=None, pos=None):
    s = f"\t\t{name} = Background {{\n\t\t\tInputs = {{\n"
    if w:
        s += _inp("UseFrameFormatSettings", 0) + _inp("Width", w) + _inp("Height", h)
    s += _inp("TopLeftRed", "%.5f" % lin(rgba[0])) + _inp("TopLeftGreen", "%.5f" % lin(rgba[1])) + _inp("TopLeftBlue", "%.5f" % lin(rgba[2])) + _inp("TopLeftAlpha", rgba[3])
    if mask:
        s += f"\t\t\t\tEffectMask = Input {{ SourceOp = \"{mask}\", Source = \"Mask\", }},\n"
    return s.rstrip(",\n") + "\n\t\t\t},\n\t\t},\n"


def _text(name, text, font, style, size_px, y_center_px, color, expr_text=None):
    st = ('"%s"' % text)
    return (f"\t\t{name} = TextPlus {{\n\t\t\tInputs = {{\n"
            + _inp("UseFrameFormatSettings", 0) + _inp("Width", W) + _inp("Height", H)
            + _inp("Center", "{ 0.5, %.5f }" % (1 - y_center_px / H))
            + _inp("StyledText", st, expr=expr_text) + _inp("Font", '"%s"' % font) + _inp("Style", '"%s"' % style)
            + _inp("Size", "%.5f" % (size_px / W * TEXT_SCALE))
            + _inp("Red1", "%.5f" % lin(color[0])) + _inp("Green1", "%.5f" % lin(color[1])) + _inp("Blue1", "%.5f" % lin(color[2]))
            + _inp("VerticalJustificationNew", 3) + _inp("HorizontalJustificationNew", 3)
            + "\t\t\t},\n\t\t\tVersion = 1\n\t\t},\n")


def _merge(name, bg, fg):
    return (f"\t\t{name} = Merge {{\n\t\t\tInputs = {{\n"
            f"\t\t\t\tBackground = Input {{ SourceOp = \"{bg}\", Source = \"Output\", }},\n"
            f"\t\t\t\tForeground = Input {{ SourceOp = \"{fg}\", Source = \"Output\", }},\n"
            "\t\t\t\tPerformDepthMerge = Input { Value = 0, }\n\t\t\t},\n\t\t},\n")


def _settings_node(percent, time_minutes):
    """Free-standing Background node that only carries two user controls (shown in the Inspector)."""
    tm = -1 if time_minutes is None else time_minutes
    lines = [
        "\t\tChargeSettings = Background {",
        "\t\t\tCtrlWZoom = false,",
        "\t\t\tNameSet = true,",
        "\t\t\tInputs = {",
        "\t\t\t\tPercent = Input { Value = %s, }," % percent,
        "\t\t\t\tTimeMinutes = Input { Value = %s, }," % tm,
        "\t\t\t},",
        "\t\t\tUserControls = ordered() {",
        "\t\t\t\tPercent = { LINKS_Name = \"Percent\", LINKID_DataType = \"Number\", INPID_InputControl = \"SliderControl\", INP_Integer = true, INP_Default = 78, INP_MinScale = 0, INP_MaxScale = 100, INP_MinAllowed = 0, INP_MaxAllowed = 100, },",
        "\t\t\t\tTimeMinutes = { LINKS_Name = \"Minutes to full (-1 = auto)\", LINKID_DataType = \"Number\", INPID_InputControl = \"SliderControl\", INP_Integer = true, INP_Default = -1, INP_MinScale = -1, INP_MaxScale = 600, INP_MinAllowed = -1, INP_MaxAllowed = 1000, },",
        "\t\t\t},",
        "\t\t},",
    ]
    return "\n".join(lines) + "\n"


def make_blocks(percent=78, time_minutes=None, arc_geom=None, xf=None, expressions=True):
    """Returns comp text for the live layer. arc_geom/xf override the calibrated geometry (see README, calibration)."""
    g = {"width": 2 * R / W, "height": 2 * R / W, "border": RING / W, "angle": 90.0, "write_pos": 0.0}  # Fusion: Width AND Height are fractions of the canvas width; the path starts at 3 o clock going counter-clockwise, Angle 90 + a horizontal flip give 12 o clock clockwise
    if arc_geom:
        g.update(arc_geom)
    x = {"size": OW / W, "aspect": (OH / H) / (OW / W)}
    if xf:
        x.update(xf)
    global EXPRESSIONS
    EXPRESSIONS = expressions
    time_text = default_time_text(percent) if time_minutes is None else f"{time_minutes // 60} h {time_minutes % 60:02d} min until full"
    s = ""
    s += _settings_node(percent, time_minutes)
    s += _bg("DynBG", (0, 0, 0, 0), W, H)
    # progress arc
    s += (f"\t\tArcMask = EllipseMask {{\n\t\t\tInputs = {{\n"
          + _inp("Solid", 0) + _inp("BorderWidth", "%.5f" % g["border"]) + _inp("CapStyle", 1)
          + _inp("WritePosition", "%.5f" % g["write_pos"])
          + _inp("WriteLength", "%.5f" % (percent / 100.0), expr=PCT_EXPR + " / 100")
          + _inp("UseFrameFormatSettings", 0) + _inp("MaskWidth", W) + _inp("MaskHeight", H)
          + _inp("Center", "{ 0.5, %.5f }" % (1 - CY / H)) + _inp("Width", "%.5f" % g["width"]) + _inp("Height", "%.5f" % g["height"])
          + _inp("Angle", "%.5f" % g["angle"])
          + "\t\t\t},\n\t\t},\n")
    s += _bg("ArcColor", GREEN + (1,), W, H, mask="ArcMask")
    # battery fill: left-anchored rectangle, width follows the percent
    bw = 62.0 / W
    s += (f"\t\tBattMask = RectangleMask {{\n\t\t\tInputs = {{\n"
          + _inp("UseFrameFormatSettings", 0) + _inp("MaskWidth", W) + _inp("MaskHeight", H)
          + _inp("Center", "{ %.5f, %.5f }" % ((BX + 5 + 31 * percent / 100.0) / W, 1 - (BY + 20) / H),
                 expr="Point((%d + 5 + 31 * %s / 100) / %d, %.5f)" % (BX, PCT_EXPR, W, 1 - (BY + 20) / H))
          + _inp("Width", "%.5f" % (bw * percent / 100.0), expr="%.5f * %s / 100" % (bw, PCT_EXPR))
          + _inp("Height", "%.5f" % (30.0 / W)) + _inp("CornerRadius", "%.5f" % (5.0 / W))
          + "\t\t\t},\n\t\t},\n")
    s += _bg("BattColor", GREEN + (1,), W, H, mask="BattMask")
    s += _text("PctText", "%d%%" % percent, "Segoe UI", "Bold", PCT_SIZE, PCT_Y - 70, (1, 1, 1),
               expr_text="string.format('%d%%', ChargeSettings.Percent)")
    s += _text("TimeText", time_text, "Segoe UI", "Regular", TIME_SIZE, TIME_Y - 18, TEXT_TIME, expr_text=TIME_EXPR)
    s += ("\t\tArcFlip = Transform {\n\t\t\tInputs = {\n\t\t\t\tFlipHoriz = Input { Value = 1, },\n"
          "\t\t\t\tInput = Input { SourceOp = \"ArcColor\", Source = \"Output\", }\n\t\t\t},\n\t\t},\n")
    s += _merge("DynM1", "DynBG", "ArcFlip")
    s += _merge("DynM2", "DynM1", "BattColor")
    s += _merge("DynM3", "DynM2", "PctText")
    s += _merge("DynM4", "DynM3", "TimeText")
    # stretch 1208 x 2340 -> 3840 x 2160 like the PNGs
    s += (f"\t\tDynXf = Transform {{\n\t\t\tInputs = {{\n" + _inp("Size", "%.6f" % x["size"]) + _inp("Aspect", "%.6f" % x["aspect"])
          + "\t\t\t\tInput = Input { SourceOp = \"DynM4\", Source = \"Output\", }\n\t\t\t},\n\t\t},\n")
    s += _bg("DynCanvas", (0, 0, 0, 0))
    s += _merge("ChargeStretched", "DynCanvas", "DynXf")
    return s
