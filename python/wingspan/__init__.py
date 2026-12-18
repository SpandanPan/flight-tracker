"""Wingspan's AI backend: every LLM call, prompt, Pydantic validation and retry lives here.

    config     .env, models, prices
    schemas    Pydantic models (Booking, Answer, Wrapped) + the JSON Schemas sent to the providers
    providers  streaming clients for Gemini Flash and Claude Haiku (urllib + Server-Sent Events)
    runner     run_structured(): stream -> parse -> validate with Pydantic -> retry once with the errors
    prompts    system prompts and prompt builders for each feature
    tasks      the 14-task baseline set with gold answers, and scoring
    report     short and full results tables
"""
__version__ = "2.1.0"
