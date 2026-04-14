"""DOM crawler that detects interactive elements and generates selectors."""

from __future__ import annotations

import logging
from typing import Any

from playwright.async_api import Page

from app.core.store import DetectedElement

logger = logging.getLogger(__name__)

DETECTION_SCRIPT = """
() => {
    const interactiveTags = ['a', 'button', 'input', 'select', 'textarea', 'form', 'label', 'details', 'summary'];
    const interactiveRoles = ['button', 'link', 'textbox', 'checkbox', 'radio', 'combobox', 'listbox',
                              'menuitem', 'tab', 'switch', 'slider', 'searchbox', 'option'];
    const results = [];

    function buildFallbackPath(el) {
        let path = '';
        let current = el;
        while (current && current !== document.body) {
            let selector = current.tagName.toLowerCase();
            if (current.id) {
                selector = '#' + CSS.escape(current.id);
                path = selector + (path ? ' > ' + path : '');
                break;
            }
            const parent = current.parentElement;
            if (parent) {
                const siblings = Array.from(parent.children).filter(c => c.tagName === current.tagName);
                if (siblings.length > 1) {
                    const index = siblings.indexOf(current) + 1;
                    selector += ':nth-of-type(' + index + ')';
                }
            }
            path = selector + (path ? ' > ' + path : '');
            current = current.parentElement;
        }
        return path;
    }

    function scoreCandidate(selector, baseScore) {
        if (!selector) return null;
        try {
            const count = document.querySelectorAll(selector).length;
            if (count <= 0) return null;
            let score = baseScore;
            if (count === 1) score += 20;
            else if (count <= 3) score += 8;
            else if (count <= 10) score += 2;
            else score -= 10;
            return { selector, count, score };
        } catch (_) {
            return null;
        }
    }

    function buildSelectorCandidates(el) {
        const out = [];
        const seen = new Set();

        function add(selector, baseScore) {
            if (!selector || seen.has(selector)) return;
            seen.add(selector);
            const scored = scoreCandidate(selector, baseScore);
            if (scored) out.push(scored);
        }

        const tag = el.tagName.toLowerCase();
        const testId = el.getAttribute('data-testid') || el.getAttribute('data-test-id') || el.getAttribute('data-cy');
        const ariaLabel = el.getAttribute('aria-label');
        const nameAttr = el.getAttribute('name');
        const placeholder = el.getAttribute('placeholder');
        const role = el.getAttribute('role');

        if (el.id) add('#' + CSS.escape(el.id), 85);
        if (testId) add('[data-testid="' + CSS.escape(testId) + '"]', 100);
        if (ariaLabel) add(tag + '[aria-label="' + CSS.escape(ariaLabel) + '"]', 78);
        if (nameAttr) add(tag + '[name="' + CSS.escape(nameAttr) + '"]', 72);
        if (placeholder) add(tag + '[placeholder="' + CSS.escape(placeholder) + '"]', 68);
        if (role) add(tag + '[role="' + CSS.escape(role) + '"]', 62);
        add(buildFallbackPath(el), 55);

        out.sort((a, b) => b.score - a.score);
        return out.slice(0, 6);
    }

    function getXPath(el) {
        if (el.id) return '//*[@id="' + el.id + '"]';
        const parts = [];
        let current = el;
        while (current && current.nodeType === Node.ELEMENT_NODE) {
            let index = 0;
            let sibling = current.previousSibling;
            while (sibling) {
                if (sibling.nodeType === Node.ELEMENT_NODE && sibling.tagName === current.tagName) index++;
                sibling = sibling.previousSibling;
            }
            const tagName = current.tagName.toLowerCase();
            const part = index > 0 ? tagName + '[' + (index + 1) + ']' : tagName;
            parts.unshift(part);
            current = current.parentNode;
        }
        return '/' + parts.join('/');
    }

    function getAttributes(el) {
        const attrs = {};
        for (const attr of el.attributes) {
            if (['style', 'class', 'id'].includes(attr.name)) continue;
            attrs[attr.name] = attr.value;
        }
        return attrs;
    }

    const allElements = document.querySelectorAll('*');
    for (const el of allElements) {
        const tag = el.tagName.toLowerCase();
        const role = el.getAttribute('role');
        const hasOnclick = el.hasAttribute('onclick') || el.hasAttribute('ng-click') || el.hasAttribute('@click');
        const isInteractive = interactiveTags.includes(tag) || interactiveRoles.includes(role) || hasOnclick;
        if (!isInteractive) continue;

        const rect = el.getBoundingClientRect();
        const isVisible = rect.width > 0 && rect.height > 0 && getComputedStyle(el).visibility !== 'hidden';

        const candidates = buildSelectorCandidates(el);
        const best = candidates[0] || { selector: buildFallbackPath(el), score: 20 };
        const confidence = Math.max(0, Math.min(1, (best.score || 0) / 100));
        const quality = confidence >= 0.75 ? 'high' : (confidence >= 0.5 ? 'medium' : 'low');

        results.push({
            tag: tag,
            text: (el.textContent || '').trim().substring(0, 100),
            css_selector: best.selector || '',
            xpath: getXPath(el),
            element_id: el.id || '',
            classes: Array.from(el.classList),
            attributes: getAttributes(el),
            selector_candidates: candidates,
            selector_confidence: confidence,
            selector_quality: quality,
            is_visible: isVisible,
            rect: {
                x: Math.round(rect.x),
                y: Math.round(rect.y),
                width: Math.round(rect.width),
                height: Math.round(rect.height)
            }
        });
    }
    return results;
}
"""


async def detect_selectors(page: Page) -> list[DetectedElement]:
    raw_elements: list[dict] = await page.evaluate(DETECTION_SCRIPT)
    elements = []
    for raw in raw_elements:
        elements.append(DetectedElement(
            tag=raw.get("tag", ""),
            text=raw.get("text", ""),
            css_selector=raw.get("css_selector", ""),
            xpath=raw.get("xpath", ""),
            element_id=raw.get("element_id", ""),
            classes=raw.get("classes", []),
            attributes=raw.get("attributes", {}),
            selector_candidates=raw.get("selector_candidates", []),
            selector_confidence=raw.get("selector_confidence", 0.0),
            selector_quality=raw.get("selector_quality", "low"),
            is_visible=raw.get("is_visible", True),
            rect=raw.get("rect", {}),
        ))
    logger.info("Detected %d interactive elements", len(elements))
    return elements


def suggest_test_cases(url: str, elements: list[DetectedElement]) -> list[dict]:
    """Analyze detected elements and suggest possible test cases."""
    suggestions: list[dict] = []

    visible = [e for e in elements if e.is_visible]
    buttons = [e for e in visible if e.tag == "button" or e.attributes.get("role") == "button"]
    links = [e for e in visible if e.tag == "a"]
    inputs = [e for e in visible if e.tag == "input"]
    selects = [e for e in visible if e.tag == "select"]
    textareas = [e for e in visible if e.tag == "textarea"]
    forms = [e for e in visible if e.tag == "form"]

    suggestions.append({
        "name": "Verify page title is not empty",
        "description": "Assert the page has a non-empty title",
        "steps": [{"action": "assert_title", "selector": "", "value": ""}],
    })

    suggestions.append({
        "name": f"Assert current URL contains domain",
        "description": "Verify the URL is correct after load",
        "steps": [{"action": "assert_url", "selector": "", "value": url.split("/")[2] if "/" in url else url}],
    })

    for btn in buttons[:10]:
        label = btn.text[:40] or btn.css_selector
        suggestions.append({
            "name": f"Click button: {label}",
            "description": f"Click '{label}' and verify no crash",
            "steps": [
                {"action": "click", "selector": btn.css_selector, "value": ""},
                {"action": "screenshot", "selector": "", "value": ""},
            ],
        })

    for link in links[:10]:
        label = link.text[:40] or link.css_selector
        href = link.attributes.get("href", "")
        if href and not href.startswith("javascript:") and not href.startswith("#"):
            suggestions.append({
                "name": f"Navigate link: {label}",
                "description": f"Click link '{label}' and verify navigation",
                "steps": [
                    {"action": "click", "selector": link.css_selector, "value": ""},
                    {"action": "screenshot", "selector": "", "value": ""},
                ],
            })

    for inp in inputs[:8]:
        input_type = inp.attributes.get("type", "text")
        label = inp.element_id or inp.attributes.get("placeholder", "") or inp.attributes.get("name", "") or inp.css_selector
        if input_type in ("text", "email", "search", "tel", "url", "password"):
            test_val = {
                "email": "test@example.com", "password": "TestPass123!",
                "tel": "5551234567", "url": "https://example.com",
            }.get(input_type, "test input")
            suggestions.append({
                "name": f"Fill input: {label}",
                "description": f"Type into '{label}' field",
                "steps": [{"action": "fill", "selector": inp.css_selector, "value": test_val}],
            })
        elif input_type in ("checkbox", "radio"):
            suggestions.append({
                "name": f"Toggle {input_type}: {label}",
                "steps": [{"action": "check", "selector": inp.css_selector, "value": ""}],
            })

    for sel in selects[:5]:
        label = sel.element_id or sel.text[:30] or sel.css_selector
        suggestions.append({
            "name": f"Select option in: {label}",
            "steps": [{"action": "click", "selector": sel.css_selector, "value": ""}],
        })

    for ta in textareas[:3]:
        label = ta.element_id or ta.attributes.get("placeholder", "") or ta.css_selector
        suggestions.append({
            "name": f"Fill textarea: {label}",
            "steps": [{"action": "fill", "selector": ta.css_selector, "value": "This is automated test data."}],
        })

    for form in forms[:5]:
        label = form.element_id or form.attributes.get("action", "") or "form"
        suggestions.append({
            "name": f"Submit form: {label}",
            "description": "Fill form fields and submit",
            "steps": [{"action": "click", "selector": f"{form.css_selector} [type='submit'], {form.css_selector} button", "value": ""}],
        })

    if visible:
        vis_checks = []
        for el in visible[:5]:
            vis_checks.append({"action": "assert_visible", "selector": el.css_selector, "value": ""})
        suggestions.append({
            "name": "Assert key elements are visible",
            "description": f"Verify {len(vis_checks)} key elements are visible",
            "steps": vis_checks,
        })

    suggestions.append({
        "name": "Full page screenshot",
        "steps": [{"action": "screenshot", "selector": "", "value": ""}],
    })

    return suggestions


def generate_pom_class(url: str, elements: list[DetectedElement], class_name: str = "GeneratedPage") -> str:
    lines = [
        "from playwright.async_api import Page",
        "",
        "",
        f"class {class_name}:",
        f'    """Auto-generated POM for {url}"""',
        "",
        "    def __init__(self, page: Page) -> None:",
        "        self.page = page",
    ]

    seen_names: set[str] = set()
    for el in elements:
        if not el.is_visible:
            continue
        name = el.element_id or el.text.replace(" ", "_").lower()[:30] or el.tag
        name = "".join(c if c.isalnum() or c == "_" else "_" for c in name)
        if not name or name[0].isdigit():
            name = f"el_{name}"
        base = name
        counter = 1
        while name in seen_names:
            name = f"{base}_{counter}"
            counter += 1
        seen_names.add(name)
        lines.append(f'        self.{name} = page.locator("{el.css_selector}")')

    lines.append("")
    lines.append(f'    async def navigate(self) -> None:')
    lines.append(f'        await self.page.goto("{url}")')
    lines.append("")

    return "\n".join(lines)
