// ImportKarty.swift: Mac aplikace „Import karty“, jen obal nad import-karty.py.
//
// Logika a pojistky (jen kopie, SHA-256, evidence, kalendář, první běh vyžaduje --od)
// jsou VÝHRADNĚ ve skriptu. Aplikace jen spouští:
//   „Ukaž plán“  -> python3 import-karty.py [--od X]           (proces okna, výstup živě)
//   „Kopírovat“  -> spust-kopii.sh [--od X]                    (odpojeně, log, přežije zavření)
// Skripty leží v balíčku aplikace (Contents/Resources, kopíruje je build.sh).
// Konfigurace: ~/.config/import-karty/config.json (viz config.example.json), stejná jako pro skripty.
// Stav kopie čte z ~/Library/Logs/import-karty.log, takže po novém otevření ukáže, kde je.
// Vysunutí karty: po úspěšné kopii (kód 0 + věta úspěchu) se jednou na běh zeptá
// „Vysunout kartu?“. Vysouvá jen svazky z řádku „Karty: …“ téhož běhu, s DCIM, nikdy svazek
// cíle, chráněný disk, interní disk ani disk, na kterém leží cíl. Který běh už měl dotaz, je
// v <log>.vysunuti (identita běhu = řádek „=== START …“).
// Automatické otevření: launchd agent (auto-otevirani.sh zapnout) pustí po připojení svazku
// karta-pripojena.py; ten při nové kartě zapíše <auto>/nahled.pozadavek a otevře aplikaci.
// Aplikace požadavek hlídá při startu i každou sekundu a pustí „Ukaž plán“ (nikdy kopii).
// Přepínač „Otevřít samo po zasunutí karty“ = klíč autoOtevirat v předvolbách aplikace.
// Po kopii: spust-kopii.sh po úspěchu pustí po-kopii.py zpracuj (volitelně fronta pro Lightroom,
// kontrola karty zakázky, červená složka). Aplikace jen čte <auto>/po-kopii.txt a výsledek
// pluginu <auto>/lr-fronta/<fronta>.vysledek a ukáže je pod výslednou větou.
// Tlačítko „Vysunout kartu“: kdykoli mimo kopii a plán, se stejnou ochranou disků.
// Žádný jazykový model, žádné volání ven.
// Build: build.sh (swiftc, bez Xcode projektu).

import AppKit
import SwiftUI

enum Cesty {
    static let env = ProcessInfo.processInfo.environment
    // Skripty: v balíčku aplikace; IMPORT_KARTY_SCRIPTS pro běh přímo z repozitáře.
    static let scripts = env["IMPORT_KARTY_SCRIPTS"] ?? (Bundle.main.resourcePath ?? ".")
    // IMPORT_KARTY_* i pro test v sandboxu
    static let skript = env["IMPORT_KARTY_SKRIPT"] ?? scripts + "/import-karty.py"
    static let spoustec = env["IMPORT_KARTY_SPOUSTEC"] ?? scripts + "/spust-kopii.sh"
    static let log = env["IMPORT_KARTY_LOG"] ?? NSHomeDirectory() + "/Library/Logs/import-karty.log"
    static let vzor = env["IMPORT_KARTY_VZOR"] ?? "import-karty.py --kopirovat"
    // Aplikace z Docku nemá Homebrew v PATH: první existující interpret.
    static let python: String = {
        if let p = env["IMPORT_KARTY_PYTHON"] { return p }
        for p in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
            where FileManager.default.isExecutableFile(atPath: p) { return p }
        return "/usr/bin/python3"
    }()
    static var ptano: String { log + ".vysunuti" }   // poslední běh, ke kterému už byl dotaz
    static let konfig: [String: Any] = {
        let p = env["IMPORT_KARTY_CONFIG"] ?? NSHomeDirectory() + "/.config/import-karty/config.json"
        guard let d = FileManager.default.contents(atPath: p),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return [:] }
        return j
    }()
    // Svazek cíle (/Volumes/<jméno>) se nevysouvá nikdy. nil = cíl je na systémovém disku.
    static let cilovySvazek: String? = {
        if let v = env["IMPORT_KARTY_CILOVY_SVAZEK"] { return v }
        let cil = (konfig["cil"] as? String) ?? "~/Pictures/Import karty"
        let c = (cil as NSString).expandingTildeInPath.components(separatedBy: "/")
        return c.count >= 3 && c[1] == "Volumes" ? "/Volumes/" + c[2] : nil
    }()
    // IMPORT_KARTY_VOLUMES jen pro test: složka s testovacím image, ať test nevidí skutečné karty
    static let volumes = env["IMPORT_KARTY_VOLUMES"] ?? "/Volumes"
    static var zamek: String { log + ".lock" }      // shlock ze spust-kopii.sh, obsahuje PID
    // Disky, které kartou nejsou nikdy (stejný seznam čte karta-pripojena.py z konfigurace).
    static let zname: Set<String> = {
        var s: Set<String> = ["Macintosh HD", "Recovery"]
        for x in (konfig["chranene_disky"] as? [String]) ?? [] { s.insert(x) }
        if let v = cilovySvazek { s.insert((v as NSString).lastPathComponent) }
        return s
    }()
    static let autoDir = env["IMPORT_KARTY_AUTO_DIR"] ?? NSHomeDirectory() + "/Library/Application Support/Import karty"
    static var pozadavek: String { autoDir + "/nahled.pozadavek" }
    static var vyrizeno: String { autoDir + "/nahled.vyrizeno" }
    static let poKopii = env["IMPORT_KARTY_PO_KOPII"] ?? scripts + "/po-kopii.py"
    static var poStav: String { autoDir + "/po-kopii.txt" }
    static var frontaDir: String { autoDir + "/lr-fronta" }
    // Stejná doména jako v auto-otevirani.sh a karta-pripojena.py
    static let predvolby = UserDefaults(suiteName: env["IMPORT_KARTY_DOMENA"] ?? "org.importkarty.app") ?? .standard
}

/// Dotaz na vysunutí pro jeden doběhlý běh.
struct DotazVysunuti: Identifiable {
    let id: String          // řádek „=== START …“
    let karty: [String]     // jen připojené svazky z řádku „Karty:“
}

/// Vysunutí karet. Čistě lokální `diskutil`, nic ven, nic nemaže.
enum Vysouvac {
    static func spust(_ cesta: String, _ args: [String]) -> (Int32, String) {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: cesta)
        p.arguments = args
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        do { try p.run() } catch { return (1, error.localizedDescription) }
        let d = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        return (p.terminationStatus, String(data: d, encoding: .utf8) ?? "")
    }

    static func info(_ svazek: String) -> [String: Any]? {
        let (rc, out) = spust("/usr/sbin/diskutil", ["info", "-plist", svazek])
        guard rc == 0, let d = out.data(using: .utf8),
              let pl = try? PropertyListSerialization.propertyList(from: d, format: nil) as? [String: Any]
        else { return nil }
        return pl
    }

    /// Proč tenhle svazek NEsmí být vysunut (nil = smí).
    static func proc_ne(_ svazek: String) -> String? {
        let s = (svazek as NSString).standardizingPath
        if !s.hasPrefix(Cesty.volumes + "/") { return "není svazek v \(Cesty.volumes)" }
        if let c = Cesty.cilovySvazek, s == c || s.hasPrefix(c + "/") {
            return "je to cílový disk"
        }
        if Cesty.zname.contains((s as NSString).lastPathComponent) { return "je to známý disk, ne karta" }
        var jeSlozka: ObjCBool = false
        if !FileManager.default.fileExists(atPath: s + "/DCIM", isDirectory: &jeSlozka) || !jeSlozka.boolValue {
            return "není připojená nebo nemá DCIM"
        }
        guard let i = info(s) else { return "diskutil ji nezná" }
        // vestavěná SD čtečka hlásí Internal = true, ale RemovableMedia = true (ověřeno 26. 12. 2026)
        if (i["Internal"] as? Bool) == true && (i["RemovableMedia"] as? Bool) != true { return "je to interní disk" }
        if let mp = i["MountPoint"] as? String, mp != s { return "není kořen svazku" }
        if let c = Cesty.cilovySvazek, let k = info(c), let kd = k["ParentWholeDisk"] as? String,
           kd == (i["ParentWholeDisk"] as? String) {
            return "leží na stejném disku jako cíl"
        }
        return nil
    }

    /// Vysune svazky, vrátí jednu větu na kartu.
    static func vysun(_ karty: [String]) -> (String, Bool) {
        var radky: [String] = []
        var chyba = false
        for k in karty {
            let jmeno = (k as NSString).lastPathComponent
            if let duvod = proc_ne(k) {
                radky.append("\(jmeno): nešlo vysunout, \(duvod).")
                chyba = true
                continue
            }
            let (rc, out) = spust("/usr/sbin/diskutil", ["eject", k])
            let txt = out.trimmingCharacters(in: .whitespacesAndNewlines)
                .replacingOccurrences(of: "\n", with: " ")
            if rc == 0 && !FileManager.default.fileExists(atPath: k + "/DCIM") {
                radky.append("\(jmeno): vysunuto, můžeš vytáhnout.")
            } else {
                let proc = txt.localizedCaseInsensitiveContains("dissent") || txt.localizedCaseInsensitiveContains("in use")
                    ? "disk je používán (zavři okna a aplikace, které na kartě něco mají otevřené). "
                    : ""
                radky.append("\(jmeno): nešlo vysunout. \(proc)diskutil: \(txt)")
                chyba = true
            }
        }
        return (radky.joined(separator: "\n"), chyba)
    }

    /// Připojené karty pro tlačítko „Vysunout kartu“: svazky s DCIM, bez cílového a chráněných disků.
    /// Jen souborový systém (levné, volá se každou sekundu); diskutil kontrola až při vysouvání.
    static func kandidati() -> [String] {
        guard let jmena = try? FileManager.default.contentsOfDirectory(atPath: Cesty.volumes) else { return [] }
        var out: [String] = []
        for jm in jmena.sorted() {
            if jm.hasPrefix(".") || Cesty.zname.contains(jm) { continue }
            let c = Cesty.volumes + "/" + jm
            if (try? FileManager.default.destinationOfSymbolicLink(atPath: c)) != nil { continue }
            var d: ObjCBool = false
            if FileManager.default.fileExists(atPath: c + "/DCIM", isDirectory: &d), d.boolValue { out.append(c) }
        }
        return out
    }

    /// Drží někdo zámek kopie? PID ze shlock souboru žije a je to spust-kopii.sh.
    static func zamekDrzi() -> Bool {
        guard let t = try? String(contentsOfFile: Cesty.zamek, encoding: .utf8),
              let pid = Int32(t.trimmingCharacters(in: .whitespacesAndNewlines)), pid > 0,
              kill(pid, 0) == 0 else { return false }
        let (rc, out) = spust("/bin/ps", ["-p", String(pid), "-o", "command="])
        return rc == 0 && out.contains("spust-kopii")
    }
}

enum Rezim { case nic, plan, kopie }

@MainActor
final class Model: ObservableObject {
    @Published var od = ""
    @Published var vystup = ""
    @Published var vysledek = ""
    @Published var chyba = false
    @Published var planBezi = false
    @Published var kopieBezi = false
    @Published var rezim: Rezim = .nic
    @Published var dotaz: DotazVysunuti?
    @Published var vysunuti = ""
    @Published var vysunutiChyba = false
    @Published var vysouvaSe = false
    @Published var autoInfo = ""
    @Published var kartyTed: [String] = []         // zasunuté karty pro tlačítko „Vysunout kartu“
    @Published var zamekKopie = false               // běží kopie (pgrep nebo zámek spust-kopii.sh)
    @Published var poKopii: [(String, Bool)] = []   // řádky pod výslednou větou, Bool = upozornění
    private var aktualniStart = ""                  // řádek „=== START“ zobrazeného běhu
    private var planZnovu = false   // požadavek přišel během plánu (druhá karta): pustit plán ještě jednou
    private var logZmena: Date?
    private var planProces: Process?
    private var timer: Timer?

    init() {
        kopieBezi = Model.bezi()
        if FileManager.default.fileExists(atPath: Cesty.log) {
            rezim = .kopie
            nactiLog()
        }
        zkontrolujKonecBehu()
        zkontrolujPozadavek()
        nactiPoKopii()
        obnovKarty()
        Model.barvyNaPozadi()
        timer = Timer.scheduledTimer(withTimeInterval: 1.0, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.tik() }
        }
    }

    var odArgs: [String] {
        let s = od.trimmingCharacters(in: .whitespaces)
        return s.isEmpty ? [] : ["--od", s]
    }

    nonisolated static func bezi() -> Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
        p.arguments = ["-f", Cesty.vzor]
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { return false }
        p.waitUntilExit()
        return p.terminationStatus == 0
    }

    private func tik() {
        kopieBezi = Model.bezi()
        obnovKarty()
        if rezim == .kopie { nactiLog() }
        nactiPoKopii()
        zkontrolujKonecBehu()
        zkontrolujPozadavek()
        if rezim == .nic && kopieBezi && vysledek.isEmpty {
            vysledek = "Kopie běží, spuštěná mimo tuto aplikaci (průběh tady není vidět). Počkej, až doběhne."
            chyba = false
        }
    }

    func ukazPlan() {
        guard !planBezi, !kopieBezi else { return }
        rezim = .plan
        vystup = "Spouštím plán (nic se nekopíruje) ...\n"
        vysledek = ""
        chyba = false
        planBezi = true
        let p = Process()
        p.executableURL = URL(fileURLWithPath: Cesty.python)
        p.arguments = ["-u", Cesty.skript] + odArgs
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        pipe.fileHandleForReading.readabilityHandler = { h in
            let d = h.availableData
            guard !d.isEmpty, let s = String(data: d, encoding: .utf8) else { return }
            Task { @MainActor [weak self] in self?.vystup += s }
        }
        p.terminationHandler = { pr in
            let rc = pr.terminationStatus
            Task { @MainActor [weak self] in
                guard let self else { return }
                // dočíst zbytek
                pipe.fileHandleForReading.readabilityHandler = nil
                let zbytek = pipe.fileHandleForReading.readDataToEndOfFile()
                if let s = String(data: zbytek, encoding: .utf8) { self.vystup += s }
                self.planBezi = false
                self.nastavVysledek(text: self.vystup, kod: rc)
                if self.planZnovu {
                    self.planZnovu = false
                    self.autoInfo = "Plán znovu, i s další zasunutou kartou. Nic se nekopíruje."
                    self.ukazPlan()
                }
            }
        }
        do { try p.run(); planProces = p } catch {
            planBezi = false
            vysledek = "Plán se nespustil: \(error.localizedDescription)"
            chyba = true
        }
    }

    func kopiruj() {
        guard !kopieBezi else { return }
        rezim = .kopie
        vystup = "Spouštím kopii na pozadí ...\n"
        vysledek = ""
        chyba = false
        let args = odArgs
        Task.detached {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/bin/bash")
            p.arguments = [Cesty.spoustec] + args
            let pipe = Pipe()
            p.standardOutput = pipe
            p.standardError = pipe
            var text = ""
            var kod: Int32 = 1
            do {
                try p.run()
                let d = pipe.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                text = String(data: d, encoding: .utf8) ?? ""
                kod = p.terminationStatus
            } catch {
                text = "Spouštěč nejde pustit: \(error.localizedDescription)"
            }
            let t = text, k = kod
            await MainActor.run {
                self.kopieBezi = Model.bezi()
                if k == 3 || k == 1 {
                    self.vysledek = t.trimmingCharacters(in: .whitespacesAndNewlines)
                    self.chyba = true
                    self.rezim = .nic
                    self.vystup += t
                } else {
                    self.nactiLog()
                }
            }
        }
    }

    /// Konec běhu v logu -> jednou na běh dotaz na vysunutí. Volá se při otevření a každou
    /// sekundu, ale log čte jen když se změnil (běh mohl skončit při zavřeném okně).
    func zkontrolujKonecBehu() {
        let attrs = try? FileManager.default.attributesOfItem(atPath: Cesty.log)
        guard let zmena = attrs?[.modificationDate] as? Date else { return }
        if zmena == logZmena { return }
        logZmena = zmena
        guard dotaz == nil, !vysouvaSe,
              let data = FileManager.default.contents(atPath: Cesty.log),
              let s = String(data: data, encoding: .utf8) else { return }
        let radky = s.components(separatedBy: "\n")
        guard let start = radky.lastIndex(where: { $0.hasPrefix("=== START") }) else { return }
        let blok = Array(radky[start...])
        guard let konec = blok.last(where: { $0.hasPrefix("=== KONEC") }) else { return }  // ještě běží
        let id = radky[start]
        let ptano = (try? String(contentsOfFile: Cesty.ptano, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if ptano == id { return }  // k tomuhle běhu už dotaz byl
        let kod = konec.components(separatedBy: "kód ").last?.trimmingCharacters(in: .whitespaces)
        let uspech = kod == "0" && blok.contains { $0.contains("Všechno z karty je na cílovém disku") }
        zapamatujPtano(id)  // i při neúspěchu: k tomuto běhu se už ptát nebude
        guard uspech,
              let r = blok.first(where: { $0.hasPrefix("Karty: ") }) else { return }
        let karty = r.dropFirst("Karty: ".count)
            .components(separatedBy: ", ")
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty && Vysouvac.proc_ne($0) == nil }
        guard !karty.isEmpty else { return }  // karty už nejsou zasunuté, není co vysouvat
        vysunuti = ""
        dotaz = DotazVysunuti(id: id, karty: karty)
        // Jen pro test v sandboxu (bez asistenčního přístupu nejde klikat zvenku).
        switch Cesty.env["IMPORT_KARTY_TEST_VYSUNOUT"] {
        case "ano": DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self.vysun() }
        case "ne": DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self.nechat() }
        case "ukaz": print("DOTAZ: \(karty.joined(separator: ", "))"); fflush(stdout)
        default: break
        }
    }

    /// Požadavek na náhled od karta-pripojena.py (zasunutá karta). Jen „Ukaž plán“, nikdy kopie.
    func zkontrolujPozadavek() {
        let attrs = try? FileManager.default.attributesOfItem(atPath: Cesty.pozadavek)
        guard let cas = attrs?[.modificationDate] as? Date else { return }
        let vyrizeno = (try? String(contentsOfFile: Cesty.vyrizeno, encoding: .utf8))
            .flatMap { Double($0.trimmingCharacters(in: .whitespacesAndNewlines)) } ?? 0
        if cas.timeIntervalSince1970 <= vyrizeno + 0.001 { return }
        try? FileManager.default.createDirectory(atPath: Cesty.autoDir, withIntermediateDirectories: true)
        try? String(format: "%.3f\n", cas.timeIntervalSince1970)
            .write(toFile: Cesty.vyrizeno, atomically: true, encoding: .utf8)
        // starý požadavek (aplikace dlouho neběžela) nespouštět, karta už nemusí být zasunutá
        if Date().timeIntervalSince(cas) > 600 { return }
        if kopieBezi {
            autoInfo = "Zasunutá karta: plán se nespustil, protože běží kopie."
            return
        }
        if planBezi {
            planZnovu = true
            autoInfo = "Přibyla další karta, plán se po doběhnutí pustí znovu i s ní."
            return
        }
        autoInfo = "Otevřeno samo po zasunutí karty. Ukazuji plán, nic se nekopíruje. Kopii pustíš tlačítkem „Kopírovat“."
        ukazPlan()
        if Cesty.env["IMPORT_KARTY_TEST_AKCE"] != nil { print("AUTO: plán spuštěn"); fflush(stdout) }
    }

    private func zapamatujPtano(_ id: String) {
        try? (id + "\n").write(toFile: Cesty.ptano, atomically: true, encoding: .utf8)
    }

    func obnovKarty() {
        let k = Vysouvac.kandidati()
        if k != kartyTed { kartyTed = k }
        let z = kopieBezi || Vysouvac.zamekDrzi()
        if z != zamekKopie { zamekKopie = z }
    }

    /// Tlačítko „Vysunout kartu“: všechny zasunuté karty, kdykoli mimo kopii a plán.
    func vysunVse() {
        obnovKarty()
        guard !zamekKopie, !planBezi, !vysouvaSe else { return }
        dotaz = nil
        let karty = kartyTed
        if karty.isEmpty {
            vysunuti = "Žádná karta není zasunutá."
            vysunutiChyba = false
            if Cesty.env["IMPORT_KARTY_TEST_VYSUNOUT_VSE"] != nil { print("VYSUNUTI_VSE: \(vysunuti)"); fflush(stdout) }
            return
        }
        vysouvaSe = true
        vysunuti = karty.count == 1 ? "Vysouvám kartu ..." : "Vysouvám karty ..."
        vysunutiChyba = false
        Task.detached {
            let (txt, ch) = Vysouvac.vysun(karty)
            await MainActor.run {
                self.vysunuti = txt
                self.vysunutiChyba = ch
                self.vysouvaSe = false
                self.obnovKarty()
                if Cesty.env["IMPORT_KARTY_TEST_VYSUNOUT_VSE"] != nil { print("VYSUNUTI_VSE: \(txt)"); fflush(stdout) }
            }
        }
    }

    func vysun() {
        guard let d = dotaz else { return }
        dotaz = nil
        vysouvaSe = true
        vysunuti = "Vysouvám kartu ..."
        vysunutiChyba = false
        let karty = d.karty
        Task.detached {
            let (txt, ch) = Vysouvac.vysun(karty)
            await MainActor.run {
                self.vysunuti = txt
                self.vysunutiChyba = ch
                self.vysouvaSe = false
                if Cesty.env["IMPORT_KARTY_TEST_VYSUNOUT"] != nil { print("VYSUNUTI: \(txt)"); fflush(stdout) }
            }
        }
    }

    func nechat() {
        dotaz = nil
        vysunuti = "Karta zůstala zasunutá."
        vysunutiChyba = false
        if Cesty.env["IMPORT_KARTY_TEST_VYSUNOUT"] != nil { print("VYSUNUTI: nechat"); fflush(stdout) }
    }

    /// Čekající červené složky zkusit při otevření (odpojeně, zapisuje jen při zavřeném Lr).
    nonisolated static func barvyNaPozadi() {
        guard Cesty.env["IMPORT_KARTY_BARVY_VYPNOUT"] == nil,
              FileManager.default.fileExists(atPath: Cesty.autoDir + "/cervene.json") else { return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: Cesty.python)
        p.arguments = [Cesty.poKopii, "barvy"]
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        try? p.run()
    }

    /// Lightroom, karta zakázky a červená po úspěšné kopii (po-kopii.txt + výsledek pluginu).
    /// Ukáže se jen k běhu, který je právě v okně (stejný řádek „=== START“).
    func nactiPoKopii() {
        guard rezim == .kopie, !aktualniStart.isEmpty,
              let s = try? String(contentsOfFile: Cesty.poStav, encoding: .utf8) else {
            if !poKopii.isEmpty { poKopii = [] }
            return
        }
        var id = "", fronta = "", lr = ""
        var karty: [String] = [], barvy: [String] = []
        for r in s.components(separatedBy: "\n") {
            guard let i = r.firstIndex(of: "=") else { continue }
            let k = String(r[..<i]), v = String(r[r.index(after: i)...])
            switch k {
            case "id": id = v
            case "fronta": fronta = v
            case "lr": lr = v
            case "karta": karty.append(v)
            case "barva": barvy.append(v)
            default: break
            }
        }
        guard id == aktualniStart else {
            if !poKopii.isEmpty { poKopii = [] }
            return
        }
        // výsledek pluginu má přednost před větou „předávám / Lightroom neběží“
        if !fronta.isEmpty,
           let v = try? String(contentsOfFile: Cesty.frontaDir + "/" + fronta + ".vysledek", encoding: .utf8),
           let veta = v.components(separatedBy: "\n").first(where: { $0.hasPrefix("veta=") }) {
            lr = String(veta.dropFirst("veta=".count))
        }
        var nove: [(String, Bool)] = []
        if !lr.isEmpty { nove.append((lr, lr.contains("nevzal") || lr.contains("chybí") || lr.contains("spadlo"))) }
        for k in karty { nove.append((k, !k.contains(" OK, "))) }
        for b in barvy { nove.append((b, b.contains("nepovedl") || b.contains("selhal"))) }
        if nove.map({ $0.0 }) != poKopii.map({ $0.0 }) {
            poKopii = nove
            // Jen pro test v sandboxu: co by se ukázalo pod výslednou větou.
            if Cesty.env["IMPORT_KARTY_TEST_PO_KOPII"] != nil {
                print("PO_KOPII:\n" + nove.map { ($0.1 ? "! " : "  ") + $0.0 }.joined(separator: "\n")); fflush(stdout)
            }
        }
    }

    /// Poslední blok logu (od posledního „=== START“).
    func nactiLog() {
        guard let data = FileManager.default.contents(atPath: Cesty.log),
              let s = String(data: data, encoding: .utf8) else { return }
        let radky = s.components(separatedBy: "\n")
        guard let start = radky.lastIndex(where: { $0.hasPrefix("=== START") }) else { return }
        let blok = Array(radky[start...])
        aktualniStart = radky[start]
        let text = blok.joined(separator: "\n")
        if text != vystup { vystup = text }
        if let konec = blok.last(where: { $0.hasPrefix("=== KONEC") }) {
            let kod = Int32(konec.components(separatedBy: "kód ").last?
                .trimmingCharacters(in: .whitespaces) ?? "") ?? 1
            let bezKonce = blok.filter { !$0.hasPrefix("===") }.joined(separator: "\n")
            nastavVysledek(text: bezKonce, kod: kod, predpona: "Poslední kopie (\(datum(blok[0]))): ")
        } else if kopieBezi {
            let posledni = blok.last(where: { !$0.trimmingCharacters(in: .whitespaces).isEmpty }) ?? ""
            vysledek = "Kopie běží. Okno můžeš zavřít, doběhne sama. Teď: \(posledni.trimmingCharacters(in: .whitespaces))"
            chyba = false
        } else {
            vysledek = "Kopie z \(datum(blok[0])) skončila bez závěrečné věty (přerušená?). Pusť „Ukaž plán“, ukáže, co na disku chybí."
            chyba = true
        }
    }

    private func datum(_ startRadek: String) -> String {
        let c = startRadek.components(separatedBy: " ")
        return c.count >= 4 ? "\(c[2]) \(c[3])" : ""
    }

    private func nastavVysledek(text: String, kod: Int32, predpona: String = "") {
        let posledni = text.components(separatedBy: "\n")
            .last(where: { !$0.trimmingCharacters(in: .whitespaces).isEmpty })?
            .trimmingCharacters(in: .whitespaces) ?? "(skript nic nevypsal)"
        vysledek = predpona + posledni
        chyba = kod != 0 || posledni.contains("NEmaž") || posledni.hasPrefix("CHYBA")
    }
}

struct ImportView: View {
    @ObservedObject var m: Model
    @AppStorage("autoOtevirat", store: Cesty.predvolby) var autoOtevirat = true
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                Button("Ukaž plán") { m.ukazPlan() }
                    .disabled(m.planBezi || m.kopieBezi)  // plán uprostřed kopie by mátl
                    .keyboardShortcut("p")
                Button("Kopírovat") { m.kopiruj() }
                    .disabled(m.kopieBezi || m.planBezi)
                    .keyboardShortcut("k")
                Text("od dne:")
                TextField("jen poprvé, např. 15.12.", text: $m.od)
                    .frame(width: 180)
                Button(m.kartyTed.count > 1 ? "Vysunout karty" : "Vysunout kartu") { m.vysunVse() }
                    .disabled(m.zamekKopie || m.planBezi || m.vysouvaSe || m.kartyTed.isEmpty)
                    .keyboardShortcut("e")
                    .help(m.zamekKopie ? "Běží kopie, vysunout půjde po jejím konci."
                          : (m.kartyTed.isEmpty ? "Žádná karta není zasunutá." : "Bezpečně vysune zasunuté karty (cílový ani jiný chráněný disk nikdy)."))
                Spacer()
                if m.planBezi || m.kopieBezi { ProgressView().controlSize(.small) }
                Text(m.kopieBezi ? "kopie běží" : (m.planBezi ? "plán běží" : ""))
                    .foregroundStyle(.secondary)
            }
            HStack {
                Toggle("Otevřít samo po zasunutí karty (jen plán, kopii pouštíš ty)", isOn: $autoOtevirat)
                    .toggleStyle(.checkbox)
                Spacer()
            }
            if m.kartyTed.isEmpty && !m.vysouvaSe {
                Text("Žádná karta není zasunutá.").foregroundStyle(.secondary)
            } else if m.zamekKopie {
                Text("Vysunout kartu půjde, až kopie doběhne.").foregroundStyle(.secondary)
            }
            if !m.autoInfo.isEmpty {
                Text(m.autoInfo).foregroundStyle(.secondary)
            }
            ScrollViewReader { proxy in
                ScrollView {
                    Text(m.vystup.isEmpty ? "Zasuň kartu a klikni na „Ukaž plán“." : m.vystup)
                        .font(.system(.body, design: .monospaced))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(8)
                    Color.clear.frame(height: 1).id("konec")
                }
                .background(Color(nsColor: .textBackgroundColor))
                .onChange(of: m.vystup) { _, _ in proxy.scrollTo("konec", anchor: .bottom) }
            }
            if !m.vysledek.isEmpty {
                Text(m.vysledek)
                    .font(.headline)
                    .foregroundStyle(m.chyba ? .red : .green)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // Po kopii: Lightroom, karta zakázky, červená složka (po-kopii.py + plugin Import karty)
            if !m.poKopii.isEmpty {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(Array(m.poKopii.enumerated()), id: \.offset) { _, r in
                        Text(r.0)
                            .foregroundStyle(r.1 ? .orange : .primary)
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            // Dotaz přímo v okně, ne jako .alert: programové zavření alertu (SwiftUI sheet)
            // shodilo aplikaci v testu 26. 12. 2026 (SIGSEGV v AppKitDialogBridge).
            if let d = m.dotaz {
                HStack(spacing: 12) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Vysunout kartu?").font(.headline)
                        Text("Karta: " + d.karty.map { ($0 as NSString).lastPathComponent }.joined(separator: ", ")
                             + ". Z karty nic nemaž, dokud nemáš i záložní kopii.")
                    }
                    Spacer()
                    Button("Nechat") { m.nechat() }
                    Button("Vysunout") { m.vysun() }.keyboardShortcut(.defaultAction)
                }
                .padding(10)
                .background(Color.accentColor.opacity(0.15), in: RoundedRectangle(cornerRadius: 8))
            }
            if !m.vysunuti.isEmpty {
                Text(m.vysunuti)
                    .foregroundStyle(m.vysunutiChyba ? .red : .primary)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding()
    }
}

struct NapovedaView: View {
    let text: String = {
        if let url = Bundle.main.url(forResource: "napoveda", withExtension: "txt"),
           let s = try? String(contentsOf: url, encoding: .utf8) { return s }
        return "Nápověda chybí v balíčku aplikace (napoveda.txt). Postav aplikaci znovu přes build.sh."
    }()
    var body: some View {
        ScrollView {
            Text(text)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding()
        }
    }
}

struct Hlavni: View {
    @StateObject var m = Model()
    @State var zalozka = 0
    var body: some View {
        TabView(selection: $zalozka) {
            ImportView(m: m).tabItem { Text("Import") }.tag(0)
            NapovedaView().tabItem { Text("Nápověda") }.tag(1)
        }
        .padding(8)
        .frame(minWidth: 820, minHeight: 520)
        .onAppear {
            // Jen pro test v sandboxu (bez asistenčního přístupu nejde klikat zvenku).
            switch Cesty.env["IMPORT_KARTY_TEST_AKCE"] {
            case "plan": m.od = "15.12."; m.ukazPlan()
            case "kopie": m.od = "15.12."; m.kopiruj()
            case "napoveda": zalozka = 1
            default: break
            }
            switch Cesty.env["IMPORT_KARTY_TEST_VYSUNOUT_VSE"] {
            case "ukaz":
                m.obnovKarty()
                let r = m.kartyTed.map { $0 + " -> " + (Vysouvac.proc_ne($0) ?? "smí se vysunout") }
                print("KARTY: zamek=\(m.zamekKopie)\n" + r.joined(separator: "\n")); fflush(stdout)
            case "ano": DispatchQueue.main.asyncAfter(deadline: .now() + 2) { m.vysunVse() }
            default: break
            }
        }
    }
}

final class Delegat: NSObject, NSApplicationDelegate {
    // Zavření okna ukončí aplikaci; kopie běží odpojeně dál (spust-kopii.sh).
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

@main
struct ImportKartyApp: App {
    @NSApplicationDelegateAdaptor(Delegat.self) var delegat
    var body: some Scene {
        Window("Import karty", id: "hlavni") { Hlavni() }
    }
}
