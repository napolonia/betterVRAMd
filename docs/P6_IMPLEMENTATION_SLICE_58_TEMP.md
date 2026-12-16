# P6 Implementation Slice 58: Chat composer picker dismissal

## Objective

Make the chat composer Tools and Library popovers dismiss naturally when they lose focus, instead of remaining open over the message input until their summary buttons are clicked again.

## Scope

- Apply the same close-on-unfocus behavior to the chat Library picker and Tools picker.
- Close a picker when focus moves outside its own panel.
- Also close it on an outside pointer press, including clicks on non-focusable page areas.
- Preserve interaction inside an open picker, including selecting Library files and using its action buttons.
- Do not change Tool availability, Library attachment behavior, or any Toolbox workflow.

## Implementation

- Added a shared `closeComposerPickerWhenUnfocused` helper.
- Bound it to `#chat-library-picker` and `.composer-tools-menu`.
- The focus handler leaves the picker open when focus moves between controls inside it, and ignores focusout events with no related target (which can occur during pointer activation). It closes only when focus is explicitly transferred outside.
- The outside-pointer handler closes the picker without requiring the outside target to receive keyboard focus.
- Added a focused static regression to `tests/test_toolbox_navigation.js`.

## Validation

The initial static regression passed, but browser testing exposed that some checkbox activations report a null `relatedTarget`. The handler now ignores that ambiguous focusout rather than closing the picker. Outside pointer presses still dismiss it. User reran `node --test tests/test_toolbox_navigation.js`: **12/12 passed**, and confirmed the corrected interaction works. Slice 58 is user-validated.

## Acceptance

- Opening Tools then clicking/focusing elsewhere closes the Tools panel.
- Opening Library then clicking/focusing elsewhere closes the Library panel.
- Clicking controls inside either panel does not prematurely close it.
- Both panels still open normally from their summary controls.
