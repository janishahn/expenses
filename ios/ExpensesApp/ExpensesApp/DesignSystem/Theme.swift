import SwiftUI
import UIKit

/// The spacing scale for padding and stack spacing. Each step has one role, so the
/// same gap reads the same everywhere.
enum Spacing {
    /// 2: between stacked lines of text, such as a title and its detail, and other
    /// hairline gaps.
    static let xxs: CGFloat = 2
    /// 4: between a figure and its words, such as "120 € of 300 €".
    static let xs: CGFloat = 4
    /// 8: between an icon and its label, and around a chart or summary in its row.
    static let s: CGFloat = 8
    /// 12: between a row's glyph, title and value, and between a chart and its legend.
    static let m: CGFloat = 12
    /// 16: between groups inside a card, and the screen's side margin.
    static let l: CGFloat = 16
    /// 20: around a sheet's form.
    static let xl: CGFloat = 20
    /// 24: between the blocks of a screen, such as messages in a chat.
    static let xxl: CGFloat = 24
}

// Colors from the web design tokens (DESIGN.md), so both apps read as one product.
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

    // Focus ring and checked state; the web's only chrome blue.
    static func focus(for scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(rgb: 0x7C95FF) : Color(rgb: 0x3B5BDB)
    }

    // Cards and list rows. In dark mode they sit a clearer step above the page than the
    // web's sheet, which has an edge ring to set it apart. Increase Contrast widens the
    // step in both modes.
    static func surface(for scheme: ColorScheme) -> Color {
        Color(uiColor: UIColor { traits in
            UIColor(rgb: surfaceRGB(dark: scheme == .dark, increased: traits.accessibilityContrast == .high))
        })
    }

    /// The surface color for UIKit appearance, such as the switch knob, which follows the
    /// trait collection.
    static let surfaceUIColor = UIColor { traits in
        UIColor(rgb: surfaceRGB(dark: traits.userInterfaceStyle == .dark, increased: traits.accessibilityContrast == .high))
    }

    private static func surfaceRGB(dark: Bool, increased: Bool) -> UInt32 {
        dark ? (increased ? 0x2E2B27 : 0x262421) : 0xFFFFFF
    }

    // Recurring spending and within-budget marks: a light ink.
    static func recurring(for scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(rgb: 0x5B5853) : Color(rgb: 0xC7C7C4)
    }

    // A recessed well inside a sheet, as behind a receipt preview.
    static func day(for scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(rgb: 0x1B1A17) : Color(rgb: 0xF2F2F0)
    }

    static func background(for scheme: ColorScheme) -> Color {
        Color(uiColor: UIColor { traits in
            let increased = traits.accessibilityContrast == .high
            return UIColor(rgb: scheme == .dark ? (increased ? 0x100F0E : 0x181715) : (increased ? 0xEBEBE8 : 0xF5F5F3))
        })
    }

    /// A category's stored palette slot, 1 to 8, as the web colors it; gray for no
    /// category and for Other.
    static func category(_ slot: Int?, for scheme: ColorScheme) -> Color {
        guard let slot else {
            return scheme == .dark ? Color(rgb: 0x77776F) : Color(rgb: 0x86867F)
        }
        let palette = categoryPalette(for: scheme)
        return Color(rgb: palette[(slot - 1) % palette.count])
    }

    /// The category hues as a plain series palette, for charts whose series are not
    /// categories.
    static func series(_ index: Int, for scheme: ColorScheme) -> Color {
        let palette = categoryPalette(for: scheme)
        return Color(rgb: palette[index % palette.count])
    }

    /// Names of the palette slots, in order, for VoiceOver.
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
    /// Tints list selection circles with the focus blue. The circle's check is always
    /// white, so the light dark-mode ink would hide it.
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

// List rows on the warm sheet color; system cells are a cooler gray in dark mode.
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

    /// The name and amount at the top of a detail screen, on the background and in line
    /// with the cards' edges and the back button, 16 points in on a phone. The row spans
    /// the screen, so the cards' rounded corner doesn't clip the first letter.
    func detailHeadSection() -> some View {
        listRowBackground(Color.clear)
            .listSectionMargins(.horizontal, 0)
            .listRowInsets(EdgeInsets(top: 0, leading: Spacing.l, bottom: 0, trailing: Spacing.l))
            .listRowSeparator(.hidden)
            .listSectionSeparator(.hidden)
    }

    /// A detail screen's title, shown in the bar once the head that holds it has scrolled
    /// away, so the bar is never blank and never repeats the head.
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
                // About the height of a head's name and amount.
                geometry.contentOffset.y + geometry.contentInsets.top > 60
            } action: { _, hidden in
                headHidden = hidden
            }
    }
}
