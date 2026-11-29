"""Prompt text sent to Qwen-Image 2.1 (exact wording fixed by the design)."""


def fill_prompt(text: str) -> str:
    t = text.strip()
    if not t:
        return ("Remove the content of the masked area and reconstruct the background so it blends "
                "seamlessly with its surroundings.")
    return (f"In the masked area, add: {t}. Match the lighting, perspective, colours and grain "
            "of the surrounding image.")


def expand_prompt(text: str) -> str:
    t = text.strip()
    if not t:
        return ("Extend the image outward into the empty area, continuing the scene seamlessly with "
                "consistent lighting, perspective and style.")
    return (f"Extend the image outward into the empty area, adding: {t}. Continue the scene seamlessly "
            "with consistent lighting, perspective and style.")


def generate_prompt(text: str) -> str:
    return text.strip()


def background_prompt(text: str) -> str:
    """One pass: an edit instruction ("remove the subject, replace the backdrop") gives the empty scene
    behind the subject, laid out around it; a description ("the background only") makes Qwen redraw it."""
    t = text.strip()
    return ("Remove the main subject (the person, animal or object in front) completely and replace the grey "
            f"backdrop with this background: {t}. Show the empty scene behind where the subject was, with "
            "matching perspective, horizon height and lighting. Empty scene: no people, no animals, no subject.")


ASPECTS = {"density": "brightness", "definition": "contrast", "wb": "white balance", "saturation": "saturation"}


def harmonize_prompt(direction: str, aspects: list[str]) -> str:
    """direction 'subject': the subject adapts to the background; 'background': the reverse."""
    what = ", ".join(ASPECTS[a] for a in aspects) or "brightness, contrast, white balance and saturation"
    if direction == "subject":
        return (f"Relight and colour-grade the subject so it matches the background: same {what} and the same "
                "light direction and colour temperature. Keep the subject's shape, identity, pose and details "
                "unchanged.")
    return (f"Colour-grade the background so it matches the subject: same {what} and the same light and "
            "colour temperature. Keep the background's content and layout unchanged.")
