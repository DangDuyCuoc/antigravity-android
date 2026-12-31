#!/usr/bin/env python3
"""
web/patch_main.py - Dynamic patcher for web/main.js.

Locates the Appearance settings block and injects the Desktop Mode toggle
if not already present. Safe, idempotent, and resilient to upstream changes.
"""

import sys
import os
import re

def patch_main(file_path):
    if not os.path.isfile(file_path):
        print(f"[web-patch] file not found: {file_path}", file=sys.stderr)
        return False

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    changed = False

    if "Desktop Mode" not in content and "ag_desktop_mode" not in content:
        # 1. State hook injection pattern in Appearance component:
        hook_pattern = re.compile(r'(var\s+[A-Za-z0-9_$]+=[A-Za-z0-9_$]+!==3,\s*[A-Za-z0-9_$]+=[A-Za-z0-9_$]+!==2,\s*[A-Za-z0-9_$]+=[A-Za-z0-9_$]+=>\s*[A-Za-z0-9_$]+=>\{.*?\};)')
        hook_match = hook_pattern.search(content)

        # 2. JSX Theme element injection: find Theme element in Appearance
        theme_idx = content.find('{label:"Theme"')
        theme_match = None
        react_id = "A"
        if theme_idx != -1:
            window_start = max(0, theme_idx - 100)
            window_end = min(len(content), theme_idx + 500)
            window_text = content[window_start:window_end]
            theme_pattern = re.compile(
                r'([A-Za-z0-9_$]+)\.createElement\(([A-Za-z0-9_$]+),\{label:"Theme",.*?onSelect:[A-Za-z0-9_$]+\}\)'
            )
            theme_match = theme_pattern.search(window_text)
            if theme_match:
                react_id = theme_match.group(1)

        if not hook_match or not theme_match:
            print(f"[web-patch] patterns not matched: hook={bool(hook_match)}, theme={bool(theme_match)}", file=sys.stderr)
            return False

        orig_hook = hook_match.group(1)
        injected_hook = (
            f"var [isDesktop,setIsDesktop]=(0,{react_id}.useState)(()=>{{"
            "try{if(window.Android&&typeof window.Android.isDesktopMode==='function')return window.Android.isDesktopMode();"
            "var s=localStorage.getItem('ag_desktop_mode');return s===null?!1:s==='true'}catch(_){return !1}});"
            f"var onDesktopToggle=(0,{react_id}.useCallback)(v=>{{"
            "setIsDesktop(v);try{localStorage.setItem('ag_desktop_mode',String(v));"
            "if(window.Android&&typeof window.Android.setDesktopMode==='function')window.Android.setDesktopMode(v)}catch(_){}},[]);"
            + orig_hook
        )

        item_comp = "v3"
        switch_comp = "dX"
        re_idx = content.find('rightElement:')
        if re_idx != -1:
            re_window = content[max(0, re_idx - 150):min(len(content), re_idx + 150)]
            item_m = re.search(r'([A-Za-z0-9_$]+)\.createElement\(([A-Za-z0-9_$]+),\{label:[^,]+,description:[^,]+,rightElement:', re_window)
            if item_m:
                item_comp = item_m.group(2)
            sw_m = re.search(r'rightElement:[A-Za-z0-9_$]+\.createElement\(([A-Za-z0-9_$]+),\{checked:', re_window)
            if sw_m:
                switch_comp = sw_m.group(1)

        orig_theme = theme_match.group(0)
        injected_theme = (
            orig_theme
            + f',{react_id}.createElement({item_comp},{{label:"Desktop Mode",description:"Use desktop viewport and user agent for the workspace",'
            + f'rightElement:{react_id}.createElement({switch_comp},{{checked:isDesktop,onCheckedChange:onDesktopToggle}})}})'
        )

        content = content.replace(orig_hook, injected_hook, 1)
        content = content.replace(orig_theme, injected_theme, 1)
        changed = True
        print("[web-patch] Successfully patched Desktop Mode toggle into main.js")
    else:
        print("[web-patch] Desktop Mode toggle already present in main.js")

    # 3. Inject External AI Gateway row (separated by a crisp horizontal line) inside bottom Model Selector panel
    if "agy-ext-gateway-item" not in content:
        panel_re = re.compile(
            r'([A-Za-z0-9_$]+)\.createElement\("div",\{"data-testid":"model-selector-panel",([^}]+)\},'
            r'([A-Za-z0-9_$]+)\.createElement\(([A-Za-z0-9_$]+),null\),'
            r'([A-Za-z0-9_$]+)\.createElement\(([A-Za-z0-9_$]+),null\)\)'
        )
        pm = panel_re.search(content)
        if not pm:
            print("[web-patch] model-selector-panel pattern not matched", file=sys.stderr)
            return False
        R = pm.group(1)
        panel_attrs = pm.group(2)
        list_comp = pm.group(4)
        footer_comp = pm.group(6)
        gw_expr = (
            f'(()=>{{"use strict";var _on=!1;try{{_on=!!(window.Android&&typeof window.Android.isModelGatewayEnabled==="function"&&window.Android.isModelGatewayEnabled())}}catch(_e){{}}'
            f'return {R}.createElement({R}.Fragment,null,'
            f'{R}.createElement("div",{{style:{{height:"1px",background:"rgba(128,128,128,0.22)",margin:"4px 6px"}}}}),'
            f'{R}.createElement("button",{{type:"button","data-testid":"agy-ext-gateway-item",'
            f'className:"flex w-full cursor-pointer items-center justify-between gap-2 rounded-md px-2 py-1.5 text-xs text-left hover:bg-secondary transition-colors",'
            f'onClick:function(ev){{ev.stopPropagation();try{{window.Android&&typeof window.Android.showModelGateway==="function"&&window.Android.showModelGateway(window.__AG_NATIVE_BRIDGE_TOKEN__||"")}}catch(_e2){{}}}}}},'
            f'{R}.createElement("span",{{className:"flex items-center gap-1.5 truncate",style:{{color:_on?"#34d399":"inherit",fontWeight:_on?600:500}}}},"\\u2699 Custom Providers & APIs"),'
            f'{R}.createElement("span",{{style:{{fontSize:"10px",padding:"1px 6px",borderRadius:"999px",fontWeight:600,'
            f'background:_on?"rgba(52,211,153,0.18)":"rgba(128,128,128,0.16)",'
            f'color:_on?"#34d399":"inherit",opacity:_on?1:0.7}}}},_on?"LIVE":"OFF")))}})()'
        )
        replacement = (
            f'{R}.createElement("div",{{"data-testid":"model-selector-panel",{panel_attrs}}},'
            f'{R}.createElement({list_comp},null),'
            f'{gw_expr},'
            f'{R}.createElement({footer_comp},null))'
        )
        content = content[:pm.start()] + replacement + content[pm.end():]
        changed = True
        print("[web-patch] Successfully injected External AI Gateway row into model-selector-panel")
    else:
        print("[web-patch] External AI Gateway row already present in main.js")

    if changed:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content)
    return True

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "main.js")
    if not patch_main(path):
        sys.exit(1)
