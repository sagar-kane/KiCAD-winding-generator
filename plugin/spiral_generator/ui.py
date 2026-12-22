"""Native wxPython port of Gemini's full dialog, using Claude's dialog pattern.

Native wx.Dialog, StaticBoxSizer, FlexGridSizer, ScrolledPanel, standard buttons,
and a custom buffered PCB preview. Geometry and turn state remain Gemini's.
"""
from __future__ import annotations
import logging
import math
import wx
import wx.lib.scrolledpanel
from .geometry import generate_spiral_winding
from .kicad_adapter import commit_winding_to_board
from .models import (SpiralConfig, SpiralShape, TraceWidthMode, InterconnectMode,
                     WindingDirection, ViaSpanMode, CopperOutputMode)
from .ui_logic import LayerSourceMode, LayerTurnState
from .zone_export import zone_polygons, topology_warnings

logger = logging.getLogger(__name__)
# PCB layer colors are functional, not application chrome.
PALETTE = ['#E04B4B','#E5B93B','#2DC4B6','#B17CE8','#F08C3A','#63C76A','#E06CA8','#4B9CE2']

def color_for(name, i):
    return PALETTE[0] if name == 'F.Cu' else PALETTE[-1] if name == 'B.Cu' else PALETTE[1+i%6]

def fmt(v):
    return f'{v:.4f}'.rstrip('0').rstrip('.') if v else '0'

class Preview(wx.Panel):
    """Buffered native preview, following Claude's custom wx drawing approach."""
    def __init__(self, parent, dialog):
        super().__init__(parent, style=wx.BORDER_THEME)
        self.dialog = dialog
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetMinSize(self.FromDIP(wx.Size(320, 280)))
        self.Bind(wx.EVT_PAINT, self.paint)
        self.Bind(wx.EVT_SIZE, lambda e: (self.Refresh(False), e.Skip()))

    def paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        dc.SetBackground(wx.Brush('#001023')); dc.Clear()
        dc.SetTextForeground(wx.Colour('#CBD5E1'))
        w,h = self.GetClientSize()
        d = self.dialog
        if not d.polygons or not d.geometry or w < 90 or h < 90:
            dc.DrawText('No valid winding preview', 12, 12); return
        gc = wx.GraphicsContext.Create(dc)
        if gc is None: return
        bounds = [p.bounds for parts in d.polygons.values() for p in parts]
        for v in d.geometry.vias:
            r=v.diameter_mm/2; x,y=v.position.x,v.position.y
            bounds.append((x-r,y-r,x+r,y+r))
        x0=min(b[0] for b in bounds); y0=min(b[1] for b in bounds)
        x1=max(b[2] for b in bounds); y1=max(b[3] for b in bounds)
        scale=min((w-70)/max(x1-x0,0.001),(h-70)/max(y1-y0,0.001))
        mx=(x0+x1)/2; my=(y0+y1)/2
        def xy(x,y): return w/2+(x-mx)*scale,h/2+(y-my)*scale
        step=next((n for n in (.5,1,2,5,10,20,50,100,200,500) if n*scale>=25),1000)
        gc.SetPen(wx.Pen('#263143',1))
        for i in range(math.floor((mx-w/2/scale)/step), math.ceil((mx+w/2/scale)/step)+1):
            x,_=xy(i*step,my); gc.StrokeLine(x,0,x,h)
        for i in range(math.floor((my-h/2/scale)/step), math.ceil((my+h/2/scale)/step)+1):
            _,y=xy(mx,i*step); gc.StrokeLine(0,y,w,y)
        c=d.config; cx,cy=xy(c.center_x_mm,c.center_y_mm)
        if c.width_mode.is_variable:
            gc.SetPen(wx.Pen('#536079',1,wx.PENSTYLE_SHORT_DASH)); gc.SetBrush(wx.TRANSPARENT_BRUSH)
            # The original Gemini diameter guides are circular references.
            for diam in (c.inner_diameter_mm,c.outer_diameter_mm):
                size=diam*scale; gc.DrawEllipse(cx-size/2,cy-size/2,size,size)
        for i,row in reversed(list(enumerate(d.state.rows))):
            if not d.visibility.get(row.layer_id, True): continue
            gc.SetPen(wx.TRANSPARENT_PEN); col=wx.Colour(color_for(row.layer_name,i)); alpha=170 if sum(d.visibility.values())>1 else 255; gc.SetBrush(wx.Brush(wx.Colour(col.Red(),col.Green(),col.Blue(),alpha)))
            for poly in d.polygons.get(row.layer_id, []):
                path=gc.CreatePath()
                for ring in [poly.exterior,*poly.interiors]:
                    coords=list(ring.coords); path.MoveToPoint(*xy(*coords[0]))
                    for pt in coords[1:]: path.AddLineToPoint(*xy(*pt))
                    path.CloseSubpath()
                gc.FillPath(path,wx.ODDEVEN_RULE)
        for v in d.geometry.vias:
            x,y=xy(v.position.x,v.position.y); r=max(3,v.diameter_mm*scale/2)
            gc.SetPen(wx.Pen('#111111')); gc.SetBrush(wx.Brush('#D9D9D9' if v.is_through else '#F5C542'))
            gc.DrawEllipse(x-r,y-r,2*r,2*r)
            r=max(1.5,v.drill_mm*scale/2); gc.SetBrush(wx.Brush('#001023')); gc.DrawEllipse(x-r,y-r,2*r,2*r)
        gc.SetBrush(wx.TRANSPARENT_BRUSH); gc.SetPen(wx.Pen('#CBD5E1',1))
        gc.StrokeLine(cx-8,cy,cx+8,cy); gc.StrokeLine(cx,cy-8,cx,cy+8)
        r=min(.5,c.inner_diameter_mm*min(1,c.aspect_ratio)/8)*scale
        gc.DrawEllipse(cx-r,cy-r,2*r,2*r)
        terminal_pairs=[pair for lid,pair in d.geometry.layer_terminals.items() if d.visibility.get(lid,True)] if d.geometry.layer_terminals else [(d.geometry.terminal_start,d.geometry.terminal_end)]
        for pt,tag,col in [(pt,tag,col) for a,b in terminal_pairs for pt,tag,col in [(a,'S','#63C76A'),(b,'E','#E5B93B')]]:
            if pt is not None:
                x,y=xy(pt.x,pt.y); gc.SetBrush(wx.Brush(col)); gc.SetPen(wx.Pen('#001023')); gc.DrawEllipse(x-7,y-7,14,14)
                gc.SetFont(self.GetFont(),wx.Colour('#001023')); tw,th=gc.GetTextExtent(tag); gc.DrawText(tag,x-tw/2,y-th/2)
        gc.SetPen(wx.Pen('#CBD5E1',2)); gc.StrokeLine(14,h-18,14+step*scale,h-18)
        gc.SetFont(self.GetFont(),wx.Colour('#CBD5E1')); gc.DrawText(f'{step:g} mm grid',18+step*scale,h-29)

class SpiralGeneratorApp(wx.Dialog):
    def __init__(self, context, refresh_callback=None):
        super().__init__(None,title='Generate Spiral Winding',style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        self.context=context; self.refresh_callback=refresh_callback
        self.state=self.new_state(); self.visibility={}; self.geometry=None; self.polygons={}; self.config=None
        self.busy=False; self.timer=None; self.fields={}; self.row_controls=[]
        outer=wx.BoxSizer(wx.VERTICAL)
        banner=wx.BoxSizer(wx.HORIZONTAL); self.info=wx.StaticText(self,label=''); banner.Add(self.info,1,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,8)
        self.button(self,banner,'Refresh from KiCad',self.refresh_board).Enable(refresh_callback is not None)
        outer.Add(banner,0,wx.EXPAND|wx.ALL,self.FromDIP(10))
        cols=wx.BoxSizer(wx.HORIZONTAL)
        self.form=wx.lib.scrolledpanel.ScrolledPanel(self,style=wx.BORDER_NONE)
        self.form.SetMinSize(self.FromDIP(wx.Size(520,400))); self.form_sizer=wx.BoxSizer(wx.VERTICAL); self.form.SetSizer(self.form_sizer)
        self.build_form(); self.form.SetupScrolling(scroll_x=False)
        cols.Add(self.form, 0, wx.EXPAND|wx.RIGHT,self.FromDIP(8))
        right=wx.BoxSizer(wx.VERTICAL)
        visbox=wx.StaticBoxSizer(wx.VERTICAL,self,'Preview layers'); visparent=visbox.GetStaticBox()
        self.layer_picker=wx.CheckListBox(visparent); self.layer_picker.SetMinSize(self.FromDIP(wx.Size(220,78)))
        self.layer_picker.Bind(wx.EVT_CHECKLISTBOX,self.change_visibility); visbox.Add(self.layer_picker,1,wx.EXPAND|wx.ALL,5)
        toggles=wx.BoxSizer(wx.HORIZONTAL); self.button(visparent,toggles,'Show all',lambda: self.set_visibility(True)); self.button(visparent,toggles,'Hide all',lambda: self.set_visibility(False)); visbox.Add(toggles,0,wx.ALL,4)
        right.Add(visbox,0,wx.EXPAND|wx.BOTTOM,6)
        self.preview=Preview(self,self); right.Add(self.preview,1,wx.EXPAND)
        summary=wx.StaticBoxSizer(wx.VERTICAL,self,'Winding summary and estimates'); sp=summary.GetStaticBox()
        self.metrics=wx.TextCtrl(sp,style=wx.TE_MULTILINE|wx.TE_READONLY|wx.TE_WORDWRAP); self.metrics.SetMinSize(self.FromDIP(wx.Size(330,145)))
        summary.Add(self.metrics,1,wx.EXPAND|wx.ALL,5); right.Add(summary,0,wx.EXPAND|wx.TOP,6)
        cols.Add(right,1,wx.EXPAND); outer.Add(cols,1,wx.EXPAND|wx.LEFT|wx.RIGHT,10)
        self.status=wx.StaticText(self,label=''); outer.Add(self.status,0,wx.EXPAND|wx.ALL,10)
        footer=wx.BoxSizer(wx.HORIZONTAL); self.button(self,footer,'Reset Defaults',self.reset); footer.AddStretchSpacer()
        buttons=wx.StdDialogButtonSizer(); self.generate=wx.Button(self,wx.ID_OK,'Generate' if context.is_connected else 'Validate (Demo)'); self.generate.SetDefault(); buttons.AddButton(self.generate); buttons.AddButton(wx.Button(self,wx.ID_CANCEL,'Close')); buttons.Realize(); footer.Add(buttons,0)
        outer.Add(footer,0,wx.EXPAND|wx.ALL,10); self.SetSizer(outer)
        self.generate.Bind(wx.EVT_BUTTON,self.on_generate)
        self.Bind(wx.EVT_CLOSE,self.on_close); self.Bind(wx.EVT_WINDOW_DESTROY,self.on_destroy)
        self.banner(); self.rebuild_rows(); self.sync(); self.update_preview()
        self.SetMinSize(self.FromDIP(wx.Size(920,610))); area=wx.Display().GetClientArea(); desired=self.FromDIP(wx.Size(1160,820)); self.SetSize((min(desired.width,area.width-30),min(desired.height,area.height-40))); self.CentreOnScreen()

    def new_state(self):
        return LayerTurnState(list(self.context.enabled_copper_layers),list(self.context.visible_copper_layers),turns_per_layer=4.0)
    def button(self,parent,sizer,label,fn):
        b=wx.Button(parent,label=label); b.Bind(wx.EVT_BUTTON,lambda e: fn()); sizer.Add(b,0,wx.RIGHT,5); return b
    def section(self,label):
        s=wx.StaticBoxSizer(wx.VERTICAL,self.form,label); self.form_sizer.Add(s,0,wx.EXPAND|wx.ALL,5)
        g=wx.FlexGridSizer(cols=2,vgap=5,hgap=8); g.AddGrowableCol(1); s.Add(g,0,wx.EXPAND|wx.ALL,7); return s,s.GetStaticBox(),g
    def field(self,parent,grid,label,ctrl):
        grid.Add(wx.StaticText(parent,label=label),0,wx.ALIGN_CENTER_VERTICAL); grid.Add(ctrl,1,wx.EXPAND); return ctrl
    def choice(self,p,g,label,enum,default,handler=None):
        labels = {TraceWidthMode: ['Constant width', 'Variable - original DCR taper', 'Variable - linear / equal R', 'Planar Magnetics - geometric taper'], InterconnectMode: ['Series - additive flux', 'Parallel - shared terminals', 'Independent - no vias'], ViaSpanMode: ['Through-hole - staggered', 'Blind / buried'], LayerSourceMode: ['Auto: Board Setup', 'Auto: Visible layers', 'Manual']}.get(enum, [e.label for e in enum])
        c=wx.Choice(p,choices=labels); c.SetToolTip('\n'.join(e.label for e in enum)); c.SetSelection(list(enum).index(default)); self.field(p,g,label,c); c.Bind(wx.EVT_CHOICE,lambda e: (handler or self.schedule)()); return c
    def text(self,p,g,label,default,handler=None):
        t=wx.TextCtrl(p,value=str(default)); self.field(p,g,label,t); t.Bind(wx.EVT_TEXT,lambda e: (handler or self.schedule)()); return t
    def check(self,p,s,label,value,fn=None):
        c=wx.CheckBox(p,label=label); c.SetValue(value); s.Add(c,0,wx.ALL,6); c.Bind(wx.EVT_CHECKBOX,lambda e: (fn or self.schedule)()); return c
    def build_form(self):
        s,p,g=self.section('Layers and turns')
        self.source=self.choice(p,g,'Layer source',LayerSourceMode,self.state.source_mode,self.source_change)
        self.count=wx.SpinCtrl(p,min=1,max=self.state.max_layers,initial=self.state.layer_count); self.field(p,g,'Number of layers',self.count); self.count.Bind(wx.EVT_SPINCTRL,lambda e:self.count_change()); self.count.Bind(wx.EVT_TEXT,lambda e:self.count_change())
        self.total=self.text(p,g,'Total turns',fmt(self.state.total_turns),lambda:self.edit_turn('total'))
        self.per=self.text(p,g,'Turns per layer',fmt(self.state.turns_per_layer),lambda:self.edit_turn('per'))
        self.custom=self.check(p,s,'Different turns on each layer',False,self.custom_change)
        row=wx.BoxSizer(wx.HORIZONTAL); self.even=self.button(p,row,'Distribute evenly',lambda:self.layer_action(self.state.distribute_total_evenly)); self.copy=self.button(p,row,'Copy layer 1 to all',lambda:self.layer_action(self.state.copy_first_layer_to_all)); s.Add(row,0,wx.ALL,6)
        self.table=wx.lib.scrolledpanel.ScrolledPanel(p,style=wx.BORDER_THEME); self.table.SetMinSize(self.FromDIP(wx.Size(330,155))); self.table_grid=wx.FlexGridSizer(cols=3,vgap=4,hgap=5); self.table_grid.AddGrowableCol(1); self.table_grid.AddGrowableCol(2); self.table.SetSizer(self.table_grid); s.Add(self.table,0,wx.EXPAND|wx.ALL,6)
        s,p,g=self.section('Winding shape and interconnection')
        self.repo_outline=self.check(p,s,'Use GitHub arc outline (zones, whole turns)',True)
        self.repo_outline.SetToolTip('Exact upstream annular arc and straight-edge construction, open terminals, no vias. Uncheck for original shapes, fractional turns, Tracks or optional stitching.')
        self.shape=self.choice(p,g,'Shape',SpiralShape,SpiralShape.CIRCULAR)
        self.width=self.choice(p,g,'Width mode',TraceWidthMode,TraceWidthMode.PLANAR_MAGNETICS)
        self.interconnect=self.choice(p,g,'Interconnection',InterconnectMode,InterconnectMode.INDEPENDENT)
        self.direction=self.choice(p,g,'Direction',WindingDirection,WindingDirection.CW)
        self.via_span=self.choice(p,g,'Via span',ViaSpanMode,ViaSpanMode.THROUGH)
        s,p,g=self.section('Dimensions')
        for key,label,value in self.defaults(): self.fields[key]=self.text(p,g,label,value)
        s,p,g=self.section('Copper thickness and electrical estimates')
        self.auto_copper=self.check(p,s,'Detect thickness from physical stackup',True)
        self.copper_oz=wx.Choice(p,choices=['0.25','0.5','1','1.5','2','2.5','3','4','5','6','Custom'])
        self.copper_oz.SetSelection(2); self.field(p,g,'Manual / fallback copper (oz)',self.copper_oz)
        self.copper_oz.Bind(wx.EVT_CHOICE,lambda e:self.schedule())
        self.custom_oz=self.text(p,g,'Custom copper (oz)','1')
        self.copper_oz.SetToolTip('Auto: use each layer physical thickness where available; manual weight is fallback. Uncheck Auto to override all layers. 1 oz = nominal 35 um.')
        s.Add(wx.StaticText(p,label='Estimates only; does not change Board Setup.'),0,wx.ALL,6)
        s,p,g=self.section('Placement and net')
        self.fields['center_x_mm']=self.text(p,g,'Center X (mm)',fmt(self.context.default_center_x_mm)); self.fields['center_y_mm']=self.text(p,g,'Center Y (mm)',fmt(self.context.default_center_y_mm))
        self.net=wx.Choice(p,choices=self.nets()); self.net.SetSelection(0); self.field(p,g,'Assign net',self.net)
        self.output=self.choice(p,g,'Place as',CopperOutputMode,CopperOutputMode.ZONES)
        self.output.SetToolTip('Zones: editable copper outlines. Tracks: native variable-width copper segments.')
        self.group=self.check(p,s,'Group copper, vias and center reference',True)
        self.move=self.check(p,s,'Start interactive move after generation',False)
        self.refill=self.check(p,s,'Refill all board zones after generation',False)
        s.Add(wx.StaticText(p,label='Center snap circle on Dwgs.User in both modes.'),0,wx.ALL,6)
    def defaults(self):
        return [('inner_diameter_mm','Inner diameter (mm)','6.0'),('outer_diameter_mm','Outer diameter (mm)','22.0'),('trace_width_mm','Constant width (mm)','0.25'),('min_trace_width_mm','Minimum inner width (mm)','0.15'),('trace_spacing_mm','Turn spacing (mm)','0.25'),('aspect_ratio','Aspect ratio (Y/X)','1.0'),('start_angle_deg','Start angle (deg)','0'),('segments_per_turn','Circle segments/turn','36'),('via_diameter_mm','Via diameter (mm)','0.6'),('via_drill_mm','Via drill (mm)','0.3')]
    def nets(self): return ['<No Net>']+[n for n in self.context.net_names if n]
    def banner(self): self.info.SetLabel(f'{self.context.board_name}  |  '+('Offline demo' if self.context.is_demo else str(self.context.kicad_version))+f'  |  {self.context.copper_layer_count} copper layers')
    def enum(self,ctrl,typ): return list(typ)[ctrl.GetSelection()]
    def source_change(self):
        if self.busy:return
        self.state.apply_source_mode(self.enum(self.source,LayerSourceMode)); self.rebuild_rows(); self.sync(); self.schedule()
    def count_change(self):
        if self.busy or self.state.source_mode != LayerSourceMode.MANUAL:return
        self.state.set_manual_layer_count(self.count.GetValue()); self.rebuild_rows(); self.sync(); self.schedule()
    def custom_change(self):
        if self.busy:return
        self.state.set_custom_per_layer(self.custom.GetValue()); self.sync(); self.schedule()
    def edit_turn(self,key,i=None):
        if self.busy:return
        if (key=='row') != self.state.custom_per_layer:return
        c=self.total if key=='total' else self.per if key=='per' else self.row_controls[i][1]
        try:
            v=float(c.GetValue()); assert math.isfinite(v) and v>=0
        except (ValueError,AssertionError): self.schedule(); return
        if key=='total': self.state.set_total_turns(v)
        elif key=='per': self.state.set_turns_per_layer(v)
        else: self.state.set_layer_turns(i,v)
        self.sync(skip=c); self.schedule()
    def layer_action(self,fn): fn(); self.sync(); self.schedule()
    def change_layer(self,i,ctrl):
        if self.busy:return
        self.state.set_row_copper_layer(i,self.context.enabled_copper_layers[ctrl.GetSelection()]); self.update_visibility(); self.schedule()
    def rebuild_rows(self):
        self.busy=True
        try:
            self.table_grid.Clear(True); self.row_controls=[]
            for name in ('#','Copper layer','Turns'): self.table_grid.Add(wx.StaticText(self.table,label=name),0,wx.ALIGN_CENTER_VERTICAL)
            choices=[l.canonical_name for l in self.context.enabled_copper_layers]
            for i,r in enumerate(self.state.rows):
                self.table_grid.Add(wx.StaticText(self.table,label=f'{i+1}'),0,wx.ALIGN_CENTER_VERTICAL)
                c=wx.Choice(self.table,choices=choices); c.SetStringSelection(r.layer_name); self.table_grid.Add(c,1,wx.EXPAND)
                t=wx.TextCtrl(self.table,value=fmt(r.turns),size=self.FromDIP(wx.Size(80,-1))); self.table_grid.Add(t,1,wx.EXPAND)
                c.Bind(wx.EVT_CHOICE,lambda e,i=i,c=c:self.change_layer(i,c)); t.Bind(wx.EVT_TEXT,lambda e,i=i:self.edit_turn('row',i)); self.row_controls.append((c,t))
            self.table.Layout(); self.table.SetupScrolling(scroll_x=False,scrollToTop=False); self.form.Layout(); self.form.FitInside(); self.update_visibility()
        finally:self.busy=False
    def update_visibility(self):
        # Called after construction, or when row choices change.
        if not hasattr(self,'layer_picker'):return
        rows=list(dict.fromkeys(r.layer_id for r in self.state.rows)); self.visibility={lid:self.visibility.get(lid,True) for lid in rows}; self.visible_ids=rows
        labels=[next(r.layer_name for r in self.state.rows if r.layer_id==lid) for lid in rows]; self.layer_picker.Set(labels)
        for i,lid in enumerate(rows):self.layer_picker.Check(i,self.visibility[lid])
    def change_visibility(self,event):
        for i,lid in enumerate(self.visible_ids):self.visibility[lid]=self.layer_picker.IsChecked(i)
        self.preview.Refresh(False)
    def set_visibility(self,value):
        for i,lid in enumerate(self.visible_ids):self.layer_picker.Check(i,value); self.visibility[lid]=value
        self.preview.Refresh(False)
    def sync(self,skip=None):
        self.busy=True
        try:
            s=self.state; self.source.SetSelection(list(LayerSourceMode).index(s.source_mode)); self.count.SetRange(1,s.max_layers); self.count.SetValue(s.layer_count); self.count.Enable(s.source_mode==LayerSourceMode.MANUAL); self.custom.SetValue(s.custom_per_layer)
            if skip is not self.total:self.total.ChangeValue(fmt(s.total_turns))
            if skip is not self.per:self.per.ChangeValue(fmt(s.turns_per_layer))
            self.total.SetEditable(not s.custom_per_layer); self.per.SetEditable(not s.custom_per_layer); self.even.Enable(s.custom_per_layer); self.copy.Enable(s.custom_per_layer)
            for (c,t),r in zip(self.row_controls,s.rows):
                c.SetStringSelection(r.layer_name); t.SetEditable(s.custom_per_layer)
                if skip is not t:t.ChangeValue(fmt(r.turns))
        finally:self.busy=False
    def schedule(self):
        if self.busy or not hasattr(self,'generate'):return
        if self.timer:self.timer.Stop()
        self.timer=wx.CallLater(160,self.update_preview)
        self.generate.Enable(False)
    def build_config(self):
        # Reject incomplete/invalid typed turns instead of committing stale state.
        entries=[t for _,t in self.row_controls] if self.state.custom_per_layer else [self.total,self.per]
        for t in entries:
            v=float(t.GetValue())
            if not math.isfinite(v) or v<0:raise ValueError('Turns must be finite and nonnegative.')
        args={key:float(ctrl.GetValue()) for key,ctrl in self.fields.items()}
        if not all(math.isfinite(v) for v in args.values()):raise ValueError('Dimensions must be finite numbers.')
        args['segments_per_turn']=int(args['segments_per_turn'])
        if sum(r.turns for r in self.state.rows)*max(args['segments_per_turn'], 8)>100000:raise ValueError('Geometry exceeds 100,000 preview segments; reduce resolution or turn count.')
        specs=self.state.to_layer_specs(); active=[l.layer_id for l in specs if l.turns>0]
        if len(active)!=len(set(active)):raise ValueError('Each active winding needs a distinct copper layer.')
        oz=float(self.custom_oz.GetValue() if self.copper_oz.GetStringSelection()=='Custom' else self.copper_oz.GetStringSelection())
        return SpiralConfig(repository_outline=self.repo_outline.GetValue(),auto_copper_thickness=self.auto_copper.GetValue(),copper_weight_oz=oz,stackup_thickness_um=dict(self.context.stackup_thickness_um),layers=specs,shape=self.enum(self.shape,SpiralShape),width_mode=self.enum(self.width,TraceWidthMode),interconnect=self.enum(self.interconnect,InterconnectMode),direction=self.enum(self.direction,WindingDirection),via_span=self.enum(self.via_span,ViaSpanMode),net_name='' if self.net.GetSelection()==0 else self.net.GetStringSelection(),group_items=self.group.GetValue(),interactive_move=self.move.GetValue(),output_mode=self.enum(self.output,CopperOutputMode),**args)
    def update_preview(self):
        if self.timer: self.timer.Stop()
        self.timer=None
        self.custom_oz.Enable(self.copper_oz.GetStringSelection()=="Custom")
        exact=self.repo_outline.GetValue()
        if exact:
            for ctrl,typ,value in [(self.shape,SpiralShape,SpiralShape.CIRCULAR),(self.width,TraceWidthMode,TraceWidthMode.PLANAR_MAGNETICS),(self.interconnect,InterconnectMode,InterconnectMode.INDEPENDENT),(self.output,CopperOutputMode,CopperOutputMode.ZONES)]:
                ctrl.SetSelection(list(typ).index(value))
            self.fields['aspect_ratio'].ChangeValue('1.0')
        for ctrl in (self.shape,self.width,self.interconnect,self.output,self.fields['aspect_ratio'],self.fields['segments_per_turn']):ctrl.Enable(not exact)
        for key in ('via_diameter_mm','via_drill_mm'):
            self.fields[key].Enable(not exact and self.enum(self.interconnect,InterconnectMode)!=InterconnectMode.INDEPENDENT and self.state.layer_count>1)
        mode=self.enum(self.width,TraceWidthMode); self.fields['outer_diameter_mm'].Enable(mode.is_variable); self.fields['trace_width_mm'].Enable(not mode.is_variable); self.fields['min_trace_width_mm'].Enable(mode.is_variable)
        self.via_span.Enable(self.enum(self.interconnect,InterconnectMode)!=InterconnectMode.INDEPENDENT and self.state.layer_count>1); self.refill.Enable(self.enum(self.output,CopperOutputMode)==CopperOutputMode.ZONES and not self.move.GetValue()); self.via_span.SetToolTip('Parallel topology uses shared through-hole terminals, as in Gemini 1.0.0.' if self.enum(self.interconnect,InterconnectMode)==InterconnectMode.PARALLEL else 'Through-hole or blind/buried series connection.')
        try:
            self.config=self.build_config(); self.geometry=generate_spiral_winding(self.config); self.polygons=zone_polygons(self.geometry)
            m=self.geometry.metrics; per=', '.join(f'{n}: {fmt(t)}T' for n,t in m.turns_per_layer)
            warnings=list(m.warnings)+topology_warnings(self.polygons)
            zones=self.config.output_mode==CopperOutputMode.ZONES
            output_summary=f"Zones: {sum(map(len,self.polygons.values()))} | {'outline edges' if self.config.repository_outline else 'source segments'}: {m.segment_count}" if zones else f"Tracks: {len(self.geometry.tracks)}"
            inspection="inspect filled zones" if zones else "inspect tracks"
            copper_lines='\n'.join(f'{n}: {t:.1f} µm ({t/35:.2f} oz, {src}) | {r*1000:.2f} mΩ | {a:.2f} A' for n,t,src,r,a in m.layer_electrical)
            txt=(f'{m.layer_count} layers | {fmt(m.total_turns)} turns ({per})\nOuter size: {m.outer_diameter_x_mm:.2f} × {m.outer_diameter_y_mm:.2f} mm\nCopper width: {m.min_trace_width_mm:.3f}–{m.max_trace_width_mm:.3f} mm | length: {m.total_copper_length_mm:.1f} mm\n{output_summary} | vias: {m.via_count}\nEstimated L: {m.estimated_inductance_uh:.2f} µH | DCR: {m.estimated_dcr_ohm:.3f} Ω ({m.dcr_reduction_pct:+.1f}% vs constant width, approx.)\nEstimated ampacity (20 °C rise): {m.estimated_ampacity_a:.2f} A\n'+('Warnings: '+' '.join(warnings) if warnings else 'No source geometry warnings.')+f'\nCopper thickness by layer:\n{copper_lines}\nEstimates: DCR at 20 °C; IPC-2221 approximate minimum width, 20 °C rise; excludes vias, current crowding and thermal coupling. {inspection} and run board DRC.')
            self.metrics.ChangeValue(txt); self.status.SetLabel(f'Ready to generate copper {self.config.output_mode.value}.'); self.generate.Enable(True)
        except Exception as exc:
            self.config=None; self.geometry=None; self.polygons={}; self.metrics.ChangeValue(f'Invalid configuration: {exc}'); self.status.SetLabel('Check winding parameters.'); self.generate.Enable(False)
        self.preview.Refresh(False)
    def refresh_board(self):
        if not self.refresh_callback:return
        try:ctx=self.refresh_callback()
        except Exception as exc:wx.MessageBox(str(exc),'Refresh failed',wx.OK|wx.ICON_ERROR,self);return
        oldnet=self.net.GetStringSelection(); self.context=ctx; self.state.enabled_copper_layers=list(ctx.enabled_copper_layers); self.state.visible_copper_layers=list(ctx.visible_copper_layers); self.state.apply_source_mode(self.state.source_mode); self.net.Set(self.nets()); self.net.SetSelection(self.nets().index(oldnet) if oldnet in self.nets() else 0); self.banner(); self.rebuild_rows(); self.sync(); self.update_preview()
    def reset(self):
        self.busy=True; self.state=self.new_state(); self.repo_outline.SetValue(True); self.auto_copper.SetValue(True); self.copper_oz.SetSelection(2); self.custom_oz.ChangeValue('1')
        for c,typ,default in [(self.shape,SpiralShape,SpiralShape.CIRCULAR),(self.width,TraceWidthMode,TraceWidthMode.PLANAR_MAGNETICS),(self.interconnect,InterconnectMode,InterconnectMode.INDEPENDENT),(self.direction,WindingDirection,WindingDirection.CW),(self.via_span,ViaSpanMode,ViaSpanMode.THROUGH),(self.output,CopperOutputMode,CopperOutputMode.ZONES)]: c.SetSelection(list(typ).index(default))
        for k,_,v in self.defaults():self.fields[k].ChangeValue(v)
        self.fields['center_x_mm'].ChangeValue(fmt(self.context.default_center_x_mm)); self.fields['center_y_mm'].ChangeValue(fmt(self.context.default_center_y_mm)); self.net.SetSelection(0); self.group.SetValue(True); self.move.SetValue(False); self.refill.SetValue(False); self.busy=False; self.rebuild_rows(); self.sync(); self.update_preview()
    def on_generate(self,event):
        if self.timer:self.timer.Stop(); self.timer=None
        self.update_preview()
        if self.config is None:return
        zones=self.config.output_mode==CopperOutputMode.ZONES
        count=sum(map(len,self.polygons.values())) if zones else len(self.geometry.tracks)
        if not self.context.is_connected:
            wx.MessageBox(f'Validated {count} {self.config.output_mode.value} and {len(self.geometry.vias)} vias. No board was modified.','Demo validation',wx.OK|wx.ICON_INFORMATION,self);return
        warnings=list(self.geometry.metrics.warnings)+topology_warnings(self.polygons)
        if not self.config.net_name:warnings.append('No net selected. Verify electrical connectivity after filling.' if zones else 'No net selected. Verify electrical connectivity.')
        if warnings and wx.MessageBox('\n'.join(warnings)+'\n\nGenerate anyway?','Winding warnings',wx.YES_NO|wx.NO_DEFAULT|wx.ICON_WARNING,self)!=wx.YES:return
        try:r=commit_winding_to_board(self.context,self.config,self.geometry,refill=zones and self.refill.GetValue() and not self.move.GetValue(),polygons=self.polygons)
        except Exception as exc:logger.exception('Winding generation failed'); wx.MessageBox(str(exc),'Generation failed',wx.OK|wx.ICON_ERROR,self);return
        self.status.SetLabel(f"Created {r['zones'] if zones else r['tracks']} {self.config.output_mode.value}, {r['vias']} vias and center snap reference.")
        if r['move_started']:self.EndModal(wx.ID_OK)
        else:wx.MessageBox(self.status.GetLabel()+'\n'+'\n'.join(r['notices'])+('\nVerify filled copper and run DRC.' if zones else '\nVerify track connectivity and run DRC.'),'Winding generated',wx.OK|wx.ICON_INFORMATION,self)
    def on_close(self,e):
        if self.timer:self.timer.Stop(); self.timer=None
        if self.IsModal():self.EndModal(wx.ID_CANCEL)
        else:e.Skip()
    def on_destroy(self,e):
        if e.GetEventObject() is self and self.timer:self.timer.Stop(); self.timer=None
        e.Skip()
    def run(self):self.ShowModal()
