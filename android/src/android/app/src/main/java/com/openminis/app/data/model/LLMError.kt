package com.openminis.app.data.model

sealed class LLMError(message: String, cause: Throwable? = null) : Exception(message, cause) {
    class InvalidApiKey(val detail: String = "") : LLMError(if (detail.isBlank()) "Invalid API key" else "Invalid API key: $detail")
    class NetworkError(cause: Throwable) : LLMError("Network error: ${cause.message}", cause)
    /**
     * Peacock Mythos: a provider that refuses the request because the conversation is longer than
     * the model's window is not a mystery the user should have to read in English. This is the one
     * refusal with an Arabic sentence that says what happened and what to do; every other provider
     * detail is passed through as it arrives.
     */
    class ProviderError(val detail: String) : LLMError(
        if (looksLikeContextOverflow(detail)) CONTEXT_OVERFLOW_AR else "Provider error: $detail",
    )
    class DecodingError(cause: Throwable) : LLMError("Decoding error: ${cause.message}", cause)
    class RateLimited(
        val retryAfterS: Int? = null,
        val isPermanentQuota: Boolean = false,
        // Peacock Mythos: keep the body; the local bridge's 429 says superseded/busy,
        // and dropping it made the chat retry a replaced request five times.
        val detail: String = "",
    ) : LLMError("Rate limited — please try again later")
    class TransientError(
        val detail: String,
        val retryAfterS: Int? = null,
    ) : LLMError("Transient error: $detail")
    class Cancelled : LLMError("Request was cancelled")
    class Unknown(cause: Throwable?) : LLMError("Unknown error: ${cause?.message}", cause)

    /** True when the provider refused because the request was longer than the model's window. */
    val isContextOverflow: Boolean
        get() = (this as? ProviderError)?.let { looksLikeContextOverflow(it.detail) } == true

    /** Pure connectivity failure — the request didn't land at all. */
    val isNetworkError: Boolean get() = this is NetworkError

    /** Worth retrying on the same provider (bounded backoff). */
    val isRetryable: Boolean get() = this is NetworkError || this is TransientError || (this is RateLimited && !isPermanentQuota)

    /** Should immediately fall back to the next model in the group — same model won't help. */
    val isFallbackable: Boolean get() = this is RateLimited || this is InvalidApiKey || this is ProviderError

    /** Short user-facing reason shown when a fallback engages. */
    val fallbackReason: String
        get() = when (this) {
            is RateLimited -> "Rate limited"
            is InvalidApiKey -> "Invalid API key"
            is ProviderError -> "Provider error"
            is TransientError -> "Transient error"
            is NetworkError -> "Network error"
            is DecodingError -> "Decoding error"
            is Cancelled -> "Cancelled"
            is Unknown -> "Unknown error"
        }

    companion object {
        const val CONTEXT_OVERFLOW_AR =
            "المحادثة بقت أطول من نافذة الموديل، فمش هينفع تتبعت زي ما هي. " +
                "هقصّر الأجزاء القديمة وأكمّل من غير ما تضيع، ولو حصل تاني افتح محادثة جديدة " +
                "أو اختار موديل بنافذة أكبر."

        /** One detector for this refusal, shared with the retry path that already looks for it. */
        fun looksLikeContextOverflow(detail: String): Boolean =
            io.github.peacockmythos.chat.ContextErrors.isContextOverflow(detail)
    }
}
