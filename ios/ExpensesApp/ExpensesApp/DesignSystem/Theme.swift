import SwiftUI
import UIKit

enum Spacing {
    static let xxs: CGFloat = 2
    static let xs: CGFloat = 4
    static let s: CGFloat = 8
    static let m: CGFloat = 12
    static let l: CGFloat = 16
    static let xl: CGFloat = 20
    static let xxl: CGFloat = 24
}

enum ExpensesTheme {
    static func accent(for scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(rgb: 0xEEEBE6) : Color(rgb: 0x1C1C1A)
    }

    static func income(for scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(rgb: 0x4CC38A) : Color(rgb: 0x18704A)
    }

    static func expense(for scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(rgb: 0xF07A63) : Color(rgb: 0xB83A26)
    }

    static func focus(for scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(rgb: 0x7C95FF) : Color(rgb: 0x3B5BDB)
    }

    static func surface(for scheme: ColorScheme) -> Color {
        Color(uiColor: UIColor { traits in
            UIColor(rgb: surfaceRGB(dark: scheme == .dark, increased: traits.accessibilityContrast == .high))
        })
    }

    static let surfaceUIColor = UIColor { traits in
        UIColor(rgb: surfaceRGB(dark: traits.userInterfaceStyle == .dark, increased: traits.accessibilityContrast == .high))
    }

    private static func surfaceRGB(dark: Bool, increased: Bool) -> UInt32 {
        dark ? (increased ? 0x2E2B27 : 0x262421) : 0xFFFFFF
    }

    static func recurring(for scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(rgb: 0x5B5853) : Color(rgb: 0xC7C7C4)
    }

    static func day(for scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(rgb: 0x1B1A17) : Color(rgb: 0xF2F2F0)
    }

    static func background(for scheme: ColorScheme) -> Color {
        Color(uiColor: UIColor { traits in
            let increased = traits.accessibilityContrast == .high
            return UIColor(rgb: scheme == .dark ? (increased ? 0x100F0E : 0x181715) : (increased ? 0xEBEBE8 : 0xF5F5F3))
        })
    }

    static func category(_ slot: Int?, for scheme: ColorScheme) -> Color {
        guard let slot else {
            return scheme == .dark ? Color(rgb: 0x77776F) : Color(rgb: 0x86867F)
        }
        let palette = categoryPalette(for: scheme)
        return Color(rgb: palette[(slot - 1) % palette.count])
    }

    static func series(_ index: Int, for scheme: ColorScheme) -> Color {
        let palette = categoryPalette(for: scheme)
        return Color(rgb: palette[index % palette.count])
    }

    static var categoryColorNames: [String] { [AppLanguage.text("Indigo"), AppLanguage.text("Green"), AppLanguage.text("Orange"), AppLanguage.text("Pink"), AppLanguage.text("Teal"), AppLanguage.text("Ochre"), AppLanguage.text("Violet"), AppLanguage.text("Brown")] }

    private static func categoryPalette(for scheme: ColorScheme) -> [UInt32] {
        scheme == .dark
            ? [0x7B86E8, 0x45B882, 0xEC8A57, 0xD872A6, 0x45B5CC, 0xE0BB4A, 0x9A80E6, 0xC99645]
            : [0x5563D1, 0x278A5C, 0xC75F2A, 0xC2508A, 0x21879C, 0xA8801A, 0x7A5BD0, 0x9A6A22]
    }
}

private extension Color {
    init(rgb: UInt32) {
        self.init(
            red: Double((rgb >> 16) & 0xFF) / 255,
            green: Double((rgb >> 8) & 0xFF) / 255,
            blue: Double(rgb & 0xFF) / 255
        )
    }
}

private extension UIColor {
    convenience init(rgb: UInt32) {
        self.init(
            red: CGFloat((rgb >> 16) & 0xFF) / 255,
            green: CGFloat((rgb >> 8) & 0xFF) / 255,
            blue: CGFloat(rgb & 0xFF) / 255,
            alpha: 1
        )
    }
}

extension View {
    func checkedTint() -> some View {
        modifier(CheckedTint())
    }
}

private struct CheckedTint: ViewModifier {
    @Environment(\.colorScheme) private var scheme

    func body(content: Content) -> some View {
        content.tint(ExpensesTheme.focus(for: scheme))
    }
}

struct ExpensesBackground: View {
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        ExpensesTheme.background(for: scheme)
            .ignoresSafeArea()
    }
}

struct ExpensesScreenStyle: ViewModifier {
    func body(content: Content) -> some View {
        content
            .scrollContentBackground(.hidden)
            .contentMargins(.top, Spacing.s, for: .scrollContent)
            .listSectionSpacing(Spacing.l)
            .background(ExpensesBackground())
    }
}

struct ExpensesRowBackground: ViewModifier {
    @Environment(\.colorScheme) private var scheme

    func body(content: Content) -> some View {
        content.listRowBackground(ExpensesTheme.surface(for: scheme))
    }
}

extension View {
    func expensesScreenStyle() -> some View {
        modifier(ExpensesScreenStyle())
    }

    func expensesRowBackground() -> some View {
        modifier(ExpensesRowBackground())
    }

    func detailHeadSection() -> some View {
        listRowBackground(Color.clear)
            .listSectionMargins(.horizontal, 0)
            .listRowInsets(EdgeInsets(top: 0, leading: Spacing.l, bottom: 0, trailing: Spacing.l))
            .listRowSeparator(.hidden)
            .listSectionSeparator(.hidden)
    }

    func detailTitle(_ title: String) -> some View {
        modifier(DetailTitle(title: title))
    }
}

private struct DetailTitle: ViewModifier {
    let title: String
    @State private var headHidden = false

    func body(content: Content) -> some View {
        content
            .navigationTitle(headHidden ? title : "")
            .onScrollGeometryChange(for: Bool.self) { geometry in
                geometry.contentOffset.y + geometry.contentInsets.top > 60
            } action: { _, hidden in
                headHidden = hidden
            }
    }
}
