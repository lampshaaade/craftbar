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
    t = text.strip()
    return (f"Replace everything except the subject with this background: {t}. Keep the subject exactly "
            "where it is, with the same size and pose. Match the lighting, perspective and colours, and add a "
            "natural contact shadow under the subject.")
