import Foundation

/// The approved minis-config path uses the same bundle switch as the Settings picker.
struct PeacockAppLanguageField: ConfigField {
    let path = "appearance.language"
    let displayName = "App language"
    let description = "Supported language code (zh-Hans, en, ja, etc.) or empty for system. "
        + "Regional aliases such as zh-CN and en-US are normalized."
    let valueSchema: ConfigValueSchema = .string(maxLength: 16)
    let access: ConfigAccess = .readwrite
    let risk: ConfigRisk = .normal
    let revertable = true
    var defaults: UserDefaults = .standard

    @MainActor
    func read() throws -> ConfigValue {
        .string(defaults.string(forKey: PeacockAppLanguage.preferenceKey) ?? "")
    }

    @MainActor
    func write(_ value: ConfigValue) throws {
        try valueSchema.validate(value)
        guard case .string(let raw) = value else {
            throw ConfigError.typeMismatch(expected: "string")
        }
        do {
            try PeacockAppLanguage.write(
                raw,
                defaults: defaults,
                localizations: PeacockAppLanguage.availableLocalizations(),
                prepareForRemount: { ViewModelCache.shared.suspendAllForTreeRemount() },
                setLanguage: Bundle.setLanguage
            )
        } catch PeacockAppLanguage.WriteError.unsupportedLanguage {
            throw ConfigError.invalidValue("Unsupported app language")
        }
    }
}
