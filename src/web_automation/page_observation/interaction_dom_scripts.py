"""The scripts interaction diagnostics run in the page, and how long a probe waits.

`_DOM_STATE_SCRIPT` lists visible dialogs, buttons and customer-type radios,
`_NODE_ID_SCRIPT` gives an element a stable id and `_ELEMENT_FROM_POINT_SCRIPT` finds what
would receive a click. Moved word for word out of `interaction_diagnostics.py` in Phase R8.
"""

from __future__ import annotations

_LOCATOR_PROBE_TIMEOUT_MS = 500

_DOM_STATE_SCRIPT = r"""
() => {
  const root = window;
  if (!root.__taskbotInteractionNodeIds) {
    root.__taskbotInteractionNodeIds = new WeakMap();
    root.__taskbotInteractionNodeSequence = 0;
  }

  const nodeId = (element) => {
    let identifier = root.__taskbotInteractionNodeIds.get(element);
    if (!identifier) {
      root.__taskbotInteractionNodeSequence += 1;
      identifier = `node-${root.__taskbotInteractionNodeSequence}`;
      root.__taskbotInteractionNodeIds.set(element, identifier);
    }
    return identifier;
  };

  const box = (element) => {
    const rect = element.getBoundingClientRect();
    if (!rect || (rect.width === 0 && rect.height === 0)) {
      return null;
    }
    return {
      x: rect.x,
      y: rect.y,
      width: rect.width,
      height: rect.height,
    };
  };

  const visible = (element) => {
    const style = window.getComputedStyle(element);
    const rect = element.getBoundingClientRect();
    return Boolean(
      element.isConnected &&
      style.display !== "none" &&
      style.visibility !== "hidden" &&
      rect.width > 0 &&
      rect.height > 0
    );
  };

  const text = (element) => (element.innerText || element.textContent || "").trim();
  const disabled = (element) => Boolean(
    element.disabled ||
    element.matches(":disabled") ||
    element.hasAttribute("disabled") ||
    element.getAttribute("aria-disabled") === "true"
  );

  const describe = (element) => ({
    node_debug_id: nodeId(element),
    tag: element.tagName.toLowerCase(),
    role: element.getAttribute("role"),
    text: text(element),
    visible: visible(element),
    enabled: !disabled(element),
    disabled: disabled(element),
    aria_disabled: element.getAttribute("aria-disabled"),
    bounding_box: box(element),
  });

  const dialogs = Array.from(
    document.querySelectorAll('[role="dialog"], dialog')
  ).filter(visible);

  const buttons = Array.from(
    document.querySelectorAll('button, [role="button"]')
  ).filter(visible);

  const customerMarker = /Jenis\s+Pelanggan|Pelanggan\s+Terdaftar|pilihan\s+jenis\s+pelanggan/i;
  const allRadios = Array.from(
    document.querySelectorAll('input[type="radio"], [role="radio"]')
  );
  const customerRadios = allRadios.filter((radio) => {
    const container = radio.closest('[role="dialog"], section, form');
    return Boolean(container && customerMarker.test(text(container)));
  });

  return {
    dialogs: dialogs.map((dialog) => ({
      ...describe(dialog),
      text: text(dialog),
    })),
    buttons: buttons.map(describe),
    customer_type_radios: customerRadios.map((radio) => {
      const label = radio.closest("label");
      return {
        ...describe(radio),
        checked: Boolean(
          radio.checked || radio.getAttribute("aria-checked") === "true"
        ),
        aria_checked: radio.getAttribute("aria-checked"),
        value: radio.getAttribute("value"),
        name: radio.getAttribute("name"),
        label_text: label ? text(label) : "",
      };
    }),
  };
}
"""

_NODE_ID_SCRIPT = r"""
(element) => {
  const root = window;
  if (!root.__taskbotInteractionNodeIds) {
    root.__taskbotInteractionNodeIds = new WeakMap();
    root.__taskbotInteractionNodeSequence = 0;
  }
  let identifier = root.__taskbotInteractionNodeIds.get(element);
  if (!identifier) {
    root.__taskbotInteractionNodeSequence += 1;
    identifier = `node-${root.__taskbotInteractionNodeSequence}`;
    root.__taskbotInteractionNodeIds.set(element, identifier);
  }
  return {attached: element.isConnected, node_debug_id: identifier};
}
"""

_ELEMENT_FROM_POINT_SCRIPT = r"""
(element, point) => {
  const top = document.elementFromPoint(point.x, point.y);
  if (!top) {
    return {
      center: point,
      target_or_descendant_at_center: false,
      top_element: null,
    };
  }
  return {
    center: point,
    target_or_descendant_at_center: top === element || element.contains(top),
    top_element: {
      tag: top.tagName.toLowerCase(),
      id: top.id || null,
      role: top.getAttribute("role"),
      class_name: typeof top.className === "string" ? top.className : "",
      text: (top.innerText || top.textContent || "").trim(),
    },
  };
}
"""
