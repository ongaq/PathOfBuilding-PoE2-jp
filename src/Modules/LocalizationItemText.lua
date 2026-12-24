-- Path of Building
--
-- Module: LocalizationItemText
-- フォーク専用: 日本語版クライアントでコピーしたアイテム文 (Ctrl+C / Ctrl+Alt+C) を、
-- Item:ParseRaw が読める英語のアイテム文に直す。Localization.lua の TItemText から、
-- 日本語のアイテム文が初めて渡されたときに読み込まれる。
--
-- 英語に戻すのに使うのは、ゲームクライアント由来のデータだけ:
--   名前       : Data/TradeItemNamesJa (ユニーク名・ベースタイプ・レア名の単語)
--   効果文     : Data/Lang/ja_stats_game (英日パターンを逆向きに索引する)
--   見出し語   : ゲームの ClientStrings で確かめた文言 (下の表)
-- モッド名 (「活発な」など) とタグの日本語はデータに無いので、{ } の見出しは、続く効果文と
-- 値の範囲を PoB のモッドデータと突き合わせて、英語のモッド名とタグを求める。
-- 英語に戻せなかった行は、落とさずそのまま返す (ParseRaw で未対応の行として残る)。
--
local localization = ...

local t_insert = table.insert
local t_concat = table.concat
local s_char = string.char

local EM_DASH = "\226\128\148" -- U+2014
local SEPARATOR = "--------"

local RARITY = {
	["ノーマル"] = "Normal",
	["マジック"] = "Magic",
	["レア"] = "Rare",
	["ユニーク"] = "Unique",
}

-- "見出し: 値" の行の見出し
local PROPERTY = {
	["品質"] = "Quality",
	["アーマー"] = "Armour",
	["回避力"] = "Evasion Rating",
	["エナジーシールド"] = "Energy Shield",
	["ルーンワード"] = "Runic Ward",
	["ブロック率"] = "Block chance",
	["物理ダメージ"] = "Physical Damage",
	["元素ダメージ"] = "Elemental Damage",
	["混沌ダメージ"] = "Chaos Damage",
	["火ダメージ"] = "Fire Damage",
	["冷気ダメージ"] = "Cold Damage",
	["雷ダメージ"] = "Lightning Damage",
	["クリティカルヒット率"] = "Critical Hit Chance",
	["秒間アタック回数"] = "Attacks per Second",
	["再装填時間"] = "Reload Time",
	["武器攻撃距離"] = "Weapon Range",
	["スピリット"] = "Spirit",
	["チャームスロット"] = "Charm Slots",
	["ソケット"] = "Sockets",
	["アイテムレベル"] = "Item Level",
	["タリスマンティア"] = "Talisman Tier",
	["半径"] = "Radius",
	["個数制限"] = "Limited to",
	["スタック数"] = "Stack Size",
	["メモ"] = "Note",
	["装備条件"] = "Requires",
	["レベル"] = "Level",
	["筋力"] = "Str",
	["器用さ"] = "Dex",
	["知性"] = "Int",
}
-- 品質の種類 ("品質 (アタックモッド): +20%") の英語は "Quality (Attack Modifiers): +20%" で、
-- Item:ParseRaw は括弧の中の語でカタリストの種類を決める。種類の英日は TradeItemNamesJa の qualityType。
-- 種類が分からないときの英語。ParseRaw は品質の値だけを読み、種類は未設定になる (どのモッドも強化しない)。
-- 品質の行を効果文として残すと、クラフト欄に文字化けした行が増えるので、こちらにする
local QUALITY_TYPE_UNKNOWN = "Unknown Modifiers"
-- 装備条件の値に出てくる語 ("レベル 65, 116 (augmented) 筋力")
local REQUIREMENT_WORDS = {
	{ "レベル", "Level" },
	{ "筋力", "Str" },
	{ "器用さ", "Dex" },
	{ "知性", "Int" },
}
local RADIUS = {
	["小"] = "Small",
	["中"] = "Medium",
	["大"] = "Large",
	["変更可能"] = "Variable",
}
-- 1 行で状態を表す行
local STATUS = {
	["コラプト状態"] = "Corrupted",
	["ダブルコラプト状態"] = "Twice Corrupted",
	["ミラー状態"] = "Mirrored",
	["聖別化"] = "Sanctified",
	["未鑑定"] = "Unidentified",
	["変更不可"] = "Unmodifiable",
	["フラクチャーアイテム"] = "Fractured Item",
	["フォイルユニーク"] = "Foil Unique",
	["冒涜プレフィックス"] = "Desecrated Prefix",
	["冒涜サフィックス"] = "Desecrated Suffix",
	["装備要求"] = "Requirements:",
}
-- { } の見出しに出てくる語 (長いものから順に置き換える)
local HEADER_WORDS = {
	{ "コラプトエンハンス", "Corruption Enhancement" },
	{ "エンハンス", "Enhancement" },
	{ "プレフィックスモッド", "Prefix Modifier" },
	{ "サフィックスモッド", "Suffix Modifier" },
	{ "暗黙モッド", "Implicit Modifier" },
	{ "ユニークモッド", "Unique Modifier" },
	{ "フラクチャー", "Fractured" },
	{ "クラフト", "Crafted" },
	{ "冒涜", "Desecrated" },
	{ "ティア:", "Tier:" },
	{ "ランク:", "Rank:" },
	{ "レベル:", "Lvl:" },
}
local UNSCALABLE_JA = " " .. EM_DASH .. " スケールできない値"
local UNSCALABLE_EN = " " .. EM_DASH .. " Unscalable Value"
-- モッド名が分からないときに見出しへ入れる名前。ParseRaw はデータに無い名前の行を {custom} として残す
-- (名前を空にすると、クラフト欄を操作したときに行が消える)
local UNKNOWN_AFFIX = "?"

local function replacePlain(s, from, to)
	local out = { }
	local pos = 1
	while true do
		local b, e = s:find(from, pos, true)
		if not b then
			break
		end
		t_insert(out, s:sub(pos, b - 1))
		t_insert(out, to)
		pos = e + 1
	end
	if pos == 1 then
		return s
	end
	t_insert(out, s:sub(pos))
	return t_concat(out)
end

-- 全角の記号は複数バイトなので、文字クラス ([…]) には入れず、文字列として比べる
local COLON_WIDE = "："
local PAREN_OPEN = "（"
local PAREN_CLOSE = "）"

local function stripColon(s)
	if s:sub(-1) == ":" then
		return s:sub(1, -2)
	elseif s:sub(-#COLON_WIDE) == COLON_WIDE then
		return s:sub(1, -#COLON_WIDE - 1)
	end
	return s
end

local function escapePattern(s)
	return (s:gsub("([%^%$%(%)%%%.%[%]%*%+%-%?])", "%%%1"))
end

-- 英語→日本語の表を逆向きにする。同じ日本語に英語が複数あるときは、prefer(英語) が真のものを優先し、
-- あとは文字列順で先のものにする (pairs の順に左右されないようにする)
local function reverseTable(tbl, prefer)
	local rev = { }
	for en, ja in pairs(tbl or { }) do
		local cur = rev[ja]
		if not cur then
			rev[ja] = en
		else
			local pNew, pCur = prefer and prefer(en) or false, prefer and prefer(cur) or false
			if (pNew and not pCur) or (pNew == pCur and en < cur) then
				rev[ja] = en
			end
		end
	end
	return rev
end

---------------------------------------------------------------------------------------------------
-- 効果文: ja_stats_game を逆向きに索引する
---------------------------------------------------------------------------------------------------

-- 値の範囲 "183(175-189)" は、値の直後に印 (\1-\8) を置いて外しておき、英語に直したあとで戻す。
-- 印を値に付けたまま運ぶので、英語と日本語で値の並び順が違っても、範囲は自分の値に付いて回る
local NUM = "([%+%-]?%d[%d,]*%.?%d*[\1-\8]?)"
local NUM_SKELETON = "[%+%-]?%d[%d,]*%.?%d*[\1-\8]?"

local function skeleton(s)
	return (s:gsub(NUM_SKELETON, "#"))
end

local reverseIndex

local function buildReverseIndex()
	local index = { }
	local ok, patTbl = pcall(LoadModule, "Data/Lang/ja_stats_game")
	if not ok or type(patTbl) ~= "table" then
		return index
	end
	for _, e in ipairs(patTbl) do
		if type(e.en) == "string" and type(e.ja) == "string" and e.en ~= "" and e.ja ~= "" then
			-- ja の {n} は「en の n 番目の #」。{n} が無ければ # を出現順に数える
			local placeholder = e.ja:find("{%d+}") and "{(%d+)}" or "(#)"
			local parts, order = { }, { }
			local pos = 1
			while true do
				local b, f, n = e.ja:find(placeholder, pos)
				if not b then
					break
				end
				t_insert(parts, escapePattern(e.ja:sub(pos, b - 1)))
				t_insert(parts, NUM)
				t_insert(order, tonumber(n) or (#order + 1))
				pos = f + 1
			end
			t_insert(parts, escapePattern(e.ja:sub(pos)))
			-- 英語側の値がすべて日本語側にも出ているものだけ使う (出ていない値は復元できない)
			local have = { }
			for _, n in ipairs(order) do
				have[n] = true
			end
			local _, enCount = e.en:gsub("#", "")
			local complete = true
			for n = 1, enCount do
				if not have[n] then
					complete = false
					break
				end
			end
			if complete then
				local key = skeleton((e.ja:gsub(placeholder, "0")))
				local list = index[key]
				if not list then
					list = { }
					index[key] = list
				end
				t_insert(list, { pat = "^" .. t_concat(parts) .. "$", en = e.en, order = order })
			end
		end
	end
	return index
end

local function applyCandidate(cand, text)
	local caps = { text:match(cand.pat) }
	if not caps[1] then
		return nil
	end
	local vals = { }
	local one = false -- 値に 1 があるか (単数形の文を選ぶのに使う)
	for k, n in ipairs(cand.order) do
		vals[n] = vals[n] or caps[k]
		if tonumber((caps[k]:gsub("[^%d%.]", ""))) == 1 then
			one = true
		end
	end
	local i = 0
	local out = cand.en:gsub("#", function()
		i = i + 1
		return vals[i] or "#"
	end)
	-- 英語側が "+#" で、取り出した値にも符号が付いているとき ("++5" "+-5") は、値の符号を残す
	return (out:gsub("%+([%+%-]%d)", "%1")), one
end

-- PoB が効果文をどこまで解釈できるか (2: 余りなく解釈できる, 1: 一部だけ, 0: 解釈できない)
local function parseScore(line)
	if not (modLib and modLib.parseMod) then
		return 0
	end
	local ok, modList, extra = pcall(modLib.parseMod, (line:gsub("[\1-\8]", "")))
	if not ok or not modList then
		return 0
	end
	return extra and 1 or 2
end

-- 単数形と複数形の違いを消した形 ("# metres" → "# metre")
local function singular(en)
	return (en:gsub("(%a)s%f[%A]", "%1"))
end

-- 同じ日本語になる英語の候補から 1 つ選ぶ。
--   1. PoB がよく解釈できるもの
--   2. 値を差し込まない文 ("an additional Projectile") は、その値だけのための文なので優先
--   3. 単数形と複数形だけが違う組 (日本語は区別しない) は、値が 1 なら短いほう、それ以外は長いほう
--   4. それ以外はデータの順で先のもの (英語の文字列順。"increased" が "reduced" より先になる)
-- の順で決める
local function chooseCandidate(cands)
	if #cands <= 1 then
		return cands[1] and cands[1].en
	end
	local best = -1
	for _, c in ipairs(cands) do
		c.score = parseScore(c.en)
		best = math.max(best, c.score)
	end
	local top = { }
	for _, c in ipairs(cands) do
		if c.score == best then
			t_insert(top, c)
		end
	end
	for _, c in ipairs(top) do
		if c.argc == 0 then
			return c.en
		end
	end
	local plural = true
	for _, c in ipairs(top) do
		if singular(c.en) ~= singular(top[1].en) then
			plural = false
			break
		end
	end
	if not plural then
		return top[1].en
	end
	local pick = top[1]
	for _, c in ipairs(top) do
		if (top[1].one and #c.en < #pick.en) or (not top[1].one and #c.en > #pick.en) then
			pick = c
		end
	end
	return pick.en
end

-- 日本語の効果文 (範囲は印に置き換え済み) を英語にする。戻せなければ nil
local function statToEnglish(text)
	reverseIndex = reverseIndex or buildReverseIndex()
	local list = reverseIndex[skeleton(text)]
	if not list then
		return nil
	end
	local cands = { }
	local seen = { }
	for _, cand in ipairs(list) do
		local en, one = applyCandidate(cand, text)
		if en and not seen[en] then
			seen[en] = true
			t_insert(cands, { en = en, argc = #cand.order, one = one })
		end
	end
	return chooseCandidate(cands)
end

-- 手で訳した文言 (ja.lua) の逆引き。ゲーム由来のパターンで戻せなかった行の最後の手段
-- (訳がゲームの文面と同じときだけ当たる)
local exactIndex

local function exactCandidates(text)
	if not exactIndex then
		exactIndex = { }
		localization:LoadLanguage("ja")
		for en, ja in pairs(localization.tables.ja or { }) do
			if type(en) == "string" and type(ja) == "string" and ja:find("[\128-\255]") and not en:find("^variant:") then
				local list = exactIndex[ja]
				if not list then
					list = { }
					exactIndex[ja] = list
				end
				t_insert(list, en)
			end
		end
	end
	local list = exactIndex[text]
	if list then
		table.sort(list)
	end
	return list
end

local function exactToEnglish(text)
	local list = exactCandidates(text)
	if not list then
		return nil
	end
	local best, bestScore
	for _, en in ipairs(list) do
		local score = parseScore(en)
		if not bestScore or score > bestScore then
			best, bestScore = en, score
		end
	end
	return best
end

---------------------------------------------------------------------------------------------------
-- 名前
---------------------------------------------------------------------------------------------------

local names -- { unique = ja→{en, ...}, base = ja→{en, ...}, baseList = { ja, ... } 長い順, rarePrefix, rareSuffix }

-- 品質の見出しは種類によって空白の有無が違う ("品質 (アタックモッド)" / "品質(防御力モッド)") ので、
-- 空白を除き、全角の括弧を半角にしてから比べる
local function normaliseQualityKey(s)
	s = replacePlain(replacePlain(s, PAREN_OPEN, "("), PAREN_CLOSE, ")")
	return (s:gsub(" ", ""))
end

local function loadNames()
	if names then
		return names
	end
	localization:LoadLanguage("ja")
	local src = localization.itemNames.ja or { }
	local function isItemBase(en)
		return data and data.getItemBase and data.getItemBase(en) ~= nil
	end
	names = {
		unique = { },
		base = { },
		rarePrefix = reverseTable(src.rarePrefix),
		rareSuffix = reverseTable(src.rareSuffix),
		baseList = { },
		-- 品質の見出し (空白と括弧を揃えたもの) → 英語の括弧の中 ("品質(アタックモッド)" → "Attack Modifiers")
		qualityType = { },
	}
	for en, ja in pairs(src.qualityType or { }) do
		names.qualityType[normaliseQualityKey(ja)] = en
	end
	-- ベースタイプは PoB が知っているものだけ。日本語名が同じベースが何組かあるので (「不気味な手袋」は
	-- Grim Gloves と Ominous Gloves)、候補をすべて持っておき、装備条件で見分ける
	for en, ja in pairs(src.type or { }) do
		if isItemBase(en) then
			if not names.base[ja] then
				names.base[ja] = { }
				t_insert(names.baseList, ja)
			end
			t_insert(names.base[ja], en)
		end
	end
	for _, list in pairs(names.base) do
		table.sort(list)
	end
	-- ユニーク名も、日本語名が同じものが何組かある (「アッツィリの軽蔑」は Atziri's Disdain と Atziri's Contempt)
	for en, ja in pairs(src.name or { }) do
		names.unique[ja] = names.unique[ja] or { }
		t_insert(names.unique[ja], en)
	end
	for _, list in pairs(names.unique) do
		table.sort(list)
	end
	-- マジックアイテムの名前 (モッド名 + ベース名) からベース名を探すときは、長い名前から試す
	table.sort(names.baseList, function(a, b)
		if #a ~= #b then
			return #a > #b
		end
		return a < b
	end)
	return names
end

-- アイテム文の装備条件 ("装備条件：レベル 65, 116 (augmented) 筋力") を読む
local REQUIREMENT_ATTRIBUTES = { str = "筋力", dex = "器用さ", int = "知性" }
local function readRequirements(lines)
	for _, line in ipairs(lines) do
		if line:sub(1, #"装備条件") == "装備条件" then
			local req = { level = tonumber(line:match("レベル%s*(%d+)")) }
			for key, word in pairs(REQUIREMENT_ATTRIBUTES) do
				req[key] = tonumber(line:match("(%d+)[^,%d]*" .. word))
			end
			return req
		end
	end
	return nil
end

-- 日本語名が同じベースの候補から、装備条件に合うものを選ぶ
local function pickBase(list, req)
	if #list == 1 or not req then
		return list[1]
	end
	local best, bestScore
	for _, en in ipairs(list) do
		local baseReq = data.getItemBase(en).req or { }
		local score = 0
		if req.level and baseReq.level and baseReq.level > req.level then
			score = score - 100 -- ベースの要求レベルより低いアイテムは無い
		end
		for key in pairs(REQUIREMENT_ATTRIBUTES) do
			local have, need = req[key], baseReq[key]
			if have and need then
				score = score + (have == need and 3 or 1)
			elseif have or need then
				score = score - 1
			end
		end
		if not bestScore or score > bestScore then
			best, bestScore = en, score
		end
	end
	return best
end

-- レア名は「前の語 + 後ろの語」を空白なしでつないだもの
local function rareNameToEnglish(ja)
	local n = loadNames()
	for cut = 1, #ja - 1 do
		local prefix = n.rarePrefix[ja:sub(1, cut)]
		if prefix then
			local suffix = n.rareSuffix[ja:sub(cut + 1)]
			if suffix then
				return prefix .. " " .. suffix
			end
		end
	end
	return nil
end

-- PoB のユニーク一覧にある (名前, ベース) の組
local uniqueTitles

local function loadUniqueTitles()
	if not uniqueTitles then
		uniqueTitles = { }
		for _, item in pairs(main and main.uniqueDB and main.uniqueDB.list or { }) do
			if item.title and item.baseName then
				uniqueTitles[item.title] = uniqueTitles[item.title] or { }
				uniqueTitles[item.title][item.baseName] = true
			end
		end
	end
	return uniqueTitles
end

-- ユニーク名を英語にする。候補が複数あるときは、PoB のユニーク一覧にあるもの (できればベースも同じもの) を選ぶ
local function uniqueToEnglish(ja, baseEn)
	local known = loadUniqueTitles()
	local list = { }
	for _, en in ipairs(loadNames().unique[ja] or { }) do
		t_insert(list, en)
	end
	local fromNames = #list
	-- 名前表に無いユニークは、手で訳した表で補う (PoB のユニーク一覧にある名前だけ)
	for _, en in ipairs(exactCandidates(ja) or { }) do
		if known[en] then
			t_insert(list, en)
		end
	end
	for _, en in ipairs(list) do
		if baseEn and known[en] and known[en][baseEn] then
			return en
		end
	end
	for _, en in ipairs(list) do
		if known[en] then
			return en
		end
	end
	return fromNames > 0 and list[1] or nil
end

local function baseToEnglish(ja, req)
	local n = loadNames()
	if n.base[ja] then
		return pickBase(n.base[ja], req)
	end
	-- 名前表に無いベースは、手で訳した表で補う (PoB が知っているベースだけ)
	for _, en in ipairs(exactCandidates(ja) or { }) do
		if data.getItemBase(en) then
			return en
		end
	end
	-- マジックアイテムなど、ベース名の前後にモッド名が付いている行
	for _, baseJa in ipairs(n.baseList) do
		if ja:find(baseJa, 1, true) then
			return pickBase(n.base[baseJa], req)
		end
	end
	return nil
end

---------------------------------------------------------------------------------------------------
-- スキル名・パッシブ名・フレーバーテキスト (ja_game)
---------------------------------------------------------------------------------------------------

local gameRev

local function loadGameRev()
	if gameRev then
		return gameRev
	end
	localization:LoadLanguage("ja")
	local game = localization.game.ja or { }
	-- 使われていない名前 ("[DNT-UNUSED] …") と同じ訳のものは、使われているほうを選ぶ
	local function inUse(en)
		return not en:find("[DNT", 1, true)
	end
	gameRev = {
		skills = reverseTable(game.skills, inUse),
		passives = reverseTable(game.passives, inUse),
		flavour = { },
	}
	for _, lines in pairs(game.flavour or { }) do
		if type(lines) == "table" then
			for _, line in ipairs(lines) do
				gameRev.flavour[line] = true
			end
		end
	end
	return gameRev
end

---------------------------------------------------------------------------------------------------
-- 行ごとの変換
---------------------------------------------------------------------------------------------------

-- 範囲ジュエルの「範囲内の(ノータブル|スモール)パッシブスキルは<効果文>も付与する」
local RADIUS_GRANT_RULES = {
	{ ja = "範囲内のノータブルパッシブスキルは", en = "Notable Passive Skills in Radius also grant " },
	{ ja = "範囲内のスモールパッシブスキルは", en = "Small Passive Skills in Radius also grant " },
}
local RADIUS_GRANT_END = "も付与する"
local PASSIVE_RADIUS_END = "の範囲内のパッシブはツリーと繋げることなく割り当てることができる"

-- 効果文の行を英語にする。戻せなければ nil
local modLineToEnglish
function modLineToEnglish(line)
	-- 行末の印 "(rune)" "(implicit)" などは日本語版でも英語のまま。外してから照合し、あとで付け直す
	local tags = ""
	while true do
		local body, tag = line:match("^(.-)%s*(%(%a+%))$")
		if not body or body == "" then
			break
		end
		line, tags = body, " " .. tag .. tags
	end
	local unscalable = ""
	if line:sub(-#UNSCALABLE_JA) == UNSCALABLE_JA then
		line = line:sub(1, -#UNSCALABLE_JA - 1)
		unscalable = UNSCALABLE_EN
	end
	local game = loadGameRev()
	-- スキルを付与: [レベル N ]スキル名
	local skill = line:match("^スキルを付与:%s*(.+)$")
	if skill then
		local level, name = skill:match("^レベル%s*(%d+)%s+(.+)$")
		local en = game.skills[name or skill]
		return en and ("Grants Skill: " .. (level and ("Level " .. level .. " ") or "") .. en .. tags) or nil
	end
	-- パッシブ名 を割り当てる
	local passive = line:match("^(.+) を割り当てる$")
	if passive and game.passives[passive] then
		return "Allocates " .. game.passives[passive] .. unscalable .. tags
	end
	if line:sub(-#PASSIVE_RADIUS_END) == PASSIVE_RADIUS_END then
		local name = game.passives[line:sub(1, -#PASSIVE_RADIUS_END - 1)]
		if name then
			return "Passives in radius of " .. name .. " can be Allocated without being connected to your tree" .. tags
		end
	end
	for _, rule in ipairs(RADIUS_GRANT_RULES) do
		if line:sub(1, #rule.ja) == rule.ja and line:sub(-#RADIUS_GRANT_END) == RADIUS_GRANT_END then
			local inner = modLineToEnglish(line:sub(#rule.ja + 1, -#RADIUS_GRANT_END - 1))
			if inner then
				return rule.en .. inner .. unscalable .. tags
			end
		end
	end
	-- 値の範囲 "183(175-189)" を印に置き換える
	local ranges = { }
	local text = line:gsub("(%d[%d,]*%.?%d*)(%(%-?[%d%.]+%-?%-?[%d%.]*%))", function(num, range)
		if #ranges >= 8 then
			return nil
		end
		t_insert(ranges, range)
		return num .. s_char(#ranges)
	end)
	local en = statToEnglish(text)
	if not en then
		-- 手で訳した文言の逆引き、その次にキーストーンの名前だけの行
		en = exactToEnglish(line) or game.passives[line]
		return en and (en .. unscalable .. tags) or nil
	end
	en = en:gsub("[\1-\8]", function(c)
		return ranges[c:byte()] or ""
	end)
	return en .. unscalable .. tags
end

-- "見出し: 値" の行を英語にする。見出しを知らなければ nil
-- 品質の種類付きの行 ("品質 (アタックモッド): +20%") を英語にする。そうでなければ nil
local function qualityTypeToEnglish(line)
	for _, colon in ipairs({ ":", COLON_WIDE }) do
		local b = line:find(colon, 1, true)
		if b then
			local key, value = normaliseQualityKey(line:sub(1, b - 1)), line:sub(b + #colon):match("^%s*(.*)$")
			if key:match("^品質%(.+%)$") then
				return "Quality (" .. (loadNames().qualityType[key] or QUALITY_TYPE_UNKNOWN) .. "): " .. value
			end
		end
	end
	return nil
end

local function propertyToEnglish(line)
	local key, value = line:match("^([^:]-):%s*(.*)$")
	if not (key and PROPERTY[key]) then
		key, value = line:match("^(.-)：%s*(.*)$")
	end
	local en = key and PROPERTY[key]
	if not en then
		return qualityTypeToEnglish(line)
	end
	if en == "Requires" then
		for _, word in ipairs(REQUIREMENT_WORDS) do
			value = replacePlain(value, word[1], word[2])
		end
	elseif en == "Radius" then
		value = RADIUS[value] or value
	end
	return en .. ": " .. value
end

-- PoB のモッドデータから、効果文と値の範囲が一致するアフィックスを探す
local affixIndexCache = setmetatable({ }, { __mode = "k" })

-- jaName は見出しに書かれた日本語の接辞名 (「活発な」など)。効果文だけで決まらないときに使う
local function findAffix(affixes, kind, enLines, jaName)
	if not affixes or #enLines == 0 then
		return nil
	end
	local index = affixIndexCache[affixes]
	if not index then
		index = { }
		for _, mod in pairs(affixes) do
			if (mod.type == "Prefix" or mod.type == "Suffix") and mod.affix and mod.affix ~= "" then
				local key = mod.type .. "\n" .. t_concat(mod, "\n")
				local list = index[key]
				if not list then
					list = { }
					index[key] = list
				end
				t_insert(list, mod)
			end
		end
		affixIndexCache[affixes] = index
	end
	local lines = { }
	for _, line in ipairs(enLines) do
		-- "+183(175-189) to maximum Life" → "+(175-189) to maximum Life" (モッドデータの書き方)
		line = line:gsub("%s*%(%a+%)$", ""):gsub("%-?%d+%.?%d*%(", "(")
		t_insert(lines, line)
	end
	local list = index[kind .. "\n" .. t_concat(lines, "\n")]
	if not list then
		-- 効果文や範囲がモッドデータと合わないときは、名前だけでは決めない。日本語名が同じ別のモッドを
		-- 選んでしまうと、ParseRaw はそのモッドの効果文に置き換えてしまう
		return nil
	end
	-- 同じ効果文・同じ範囲でモッド名が違うものがあれば、日本語の名前で選ぶ (英語名が 1 つに決まるときだけ)
	for _, mod in ipairs(list) do
		if mod.affix ~= list[1].affix then
			local pick
			for _, candidate in ipairs(list) do
				if jaName and TAffix and TAffix(candidate) == jaName then
					if pick and pick.affix ~= candidate.affix then
						return nil
					end
					pick = pick or candidate
				end
			end
			return pick
		end
	end
	return list[1]
end

-- マジックアイテムの名前 ("活発な 熊の 兵士の胴鎧") を英語 ("Vigorous Soldier Cuirass of the Bear") にする。
-- 日本語は「接頭辞 接尾辞 ベース名」、英語は「接頭辞 ベース名 接尾辞」の順 (ゲームの MagicNamePrefixSuffix)。
-- 接辞名を英語に戻せないときは、ベース名だけを返す (接辞が { } の見出しで分かれば、PoB が名前を付け直す)
local function magicNameToEnglish(ja, baseEn, affixes)
	local src = localization.itemNames.ja or { }
	local baseJa = src.type and src.type[baseEn]
	if not (TAffix and affixes and baseJa) then
		return baseEn
	end
	local b, e = ja:find(baseJa, 1, true)
	if not b or e ~= #ja then
		return baseEn
	end
	local tokens = { }
	for token in ja:sub(1, b - 1):gmatch("%S+") do
		t_insert(tokens, token)
	end
	if #tokens == 0 or #tokens > 2 then
		return baseEn
	end
	-- 語ごとに、日本語名が同じモッドの英語名を種類別に集める
	local found = { }
	for i, token in ipairs(tokens) do
		found[i] = { Prefix = { }, Suffix = { } }
	end
	for _, mod in pairs(affixes) do
		if (mod.type == "Prefix" or mod.type == "Suffix") and mod.affix and mod.affix ~= "" then
			local modJa = TAffix(mod)
			for i, token in ipairs(tokens) do
				if modJa == token then
					found[i][mod.type][mod.affix] = true
				end
			end
		end
	end
	local function only(set)
		local name = next(set)
		return name and next(set, name) == nil and name or nil
	end
	local prefix, suffix
	if #tokens == 2 then
		prefix, suffix = only(found[1].Prefix), only(found[2].Suffix)
		if not (prefix and suffix) then
			return baseEn
		end
	else
		prefix, suffix = only(found[1].Prefix), only(found[1].Suffix)
		-- 接頭辞にも接尾辞にも同じ日本語名があるときは決められない
		if (prefix and next(found[1].Suffix)) or (suffix and next(found[1].Prefix)) or not (prefix or suffix) then
			return baseEn
		end
	end
	return (prefix and (prefix .. " ") or "") .. baseEn .. (suffix and (" " .. suffix) or "")
end

-- { } の見出し行を英語にする。enLines は、この見出しに続く効果文 (英語に直したもの)
-- 暗黙モッドの見出しのタグ。効果文がベースの暗黙モッドと一致すれば、ベースのデータが持つタグを返す。
-- 英語のアイテム文では見出しにタグが付き、カタリスト品質がタグで効くので、ここで付けておく
local function implicitTags(base, enLines)
	if not (base and type(base.implicit) == "string" and type(base.implicitModTypes) == "table" and #enLines > 0) then
		return nil
	end
	local function norm(s)
		-- "+9(7-13)%" → "+(7-13)%" (ベースのデータは範囲だけを持つ) にしてから、数字を # にそろえる
		s = s:gsub("%-?[%d%.]+(%(%-?[%d%.]+%-%-?[%d%.]+%))", "%1")
		return (s:gsub("%d+%.?%d*", "#"):lower())
	end
	local baseLines = { }
	for baseLine in (base.implicit .. "\n"):gmatch("([^\n]*)\n") do
		t_insert(baseLines, norm(baseLine))
	end
	local tags, seen = { }, { }
	for _, en in ipairs(enLines) do
		local found
		for i, baseLine in ipairs(baseLines) do
			if baseLine == norm(en) then
				found = i
				break
			end
		end
		if not found then
			return nil
		end
		for _, tag in ipairs(base.implicitModTypes[found] or { }) do
			if not seen[tag] then
				seen[tag] = true
				t_insert(tags, tag)
			end
		end
	end
	return #tags > 0 and tags or nil
end

local function headerToEnglish(line, affixes, enLines, base)
	local inner = line:match("^{%s*(.-)%s*}$")
	if not inner then
		return line
	end
	-- " — タグ, タグ" は外す (タグの日本語と英語の対応はデータに無い。タグはモッドデータから付ける)
	local head = inner:match("^(.-)%s+" .. EM_DASH) or inner
	local hasName = false
	local jaName
	head = head:gsub("%s*「(.-)」", function(name)
		hasName = true
		jaName = name ~= "" and name or nil
		return " \"\1\""
	end, 1)
	for _, word in ipairs(HEADER_WORDS) do
		head = replacePlain(head, word[1], word[2])
	end
	local tags = ""
	if hasName then
		local kind = head:find("Prefix Modifier", 1, true) and "Prefix" or head:find("Suffix Modifier", 1, true) and "Suffix"
		local mod = kind and findAffix(affixes, kind, enLines, jaName)
		head = head:gsub("\1", function()
			return mod and mod.affix or UNKNOWN_AFFIX
		end)
		if mod and mod.modTags and #mod.modTags > 0 then
			tags = " " .. EM_DASH .. " " .. t_concat(mod.modTags, ", ")
		end
	elseif head == "Implicit Modifier" then
		local implicit = implicitTags(base, enLines)
		if implicit then
			tags = " " .. EM_DASH .. " " .. t_concat(implicit, ", ")
		end
	end
	return "{ " .. head .. tags .. " }"
end

---------------------------------------------------------------------------------------------------
-- アイテム文全体の変換
---------------------------------------------------------------------------------------------------

local function convert(raw)
	local lines = { }
	for line in (raw:gsub("\r", "") .. "\n"):gmatch("([^\n]*)\n") do
		line = line:gsub("^%s+", ""):gsub("%s+$", "")
		if line ~= "" then
			t_insert(lines, line)
		end
	end
	local l = 1
	if lines[l] and lines[l]:match("^アイテムクラス") then
		l = l + 1 -- アイテムクラスはベースタイプから決まるので落とす (ParseRaw も読み飛ばす)
	end
	local rarityJa = lines[l] and (lines[l]:match("^レアリティ:%s*(.+)$") or lines[l]:match("^レアリティ：%s*(.+)$"))
	local rarity = rarityJa and RARITY[rarityJa]
	if not rarity then
		return nil -- 日本語のアイテム文ではない
	end
	l = l + 1
	local out = { "Rarity: " .. rarity }

	-- 名前の行 (最初の区切り線まで)
	local nameLines = { }
	while lines[l] and lines[l] ~= SEPARATOR do
		t_insert(nameLines, lines[l])
		l = l + 1
	end
	local baseEn
	local req = readRequirements(lines)
	local hasTitle = (rarity == "Rare" or rarity == "Unique") and #nameLines >= 2
	local baseIndex = hasTitle and 2 or 1
	if nameLines[baseIndex] then
		baseEn = baseToEnglish(nameLines[baseIndex], req)
	end
	local base = baseEn and data and data.getItemBase and data.getItemBase(baseEn)
	local affixes = base and data.itemMods and ((base.subType and data.itemMods[base.type .. base.subType])
		or data.itemMods[base.type]
		or data.itemMods.Item)
	for i, line in ipairs(nameLines) do
		if hasTitle and i == 1 then
			if rarity == "Unique" then
				line = uniqueToEnglish(line, baseEn) or line
			else
				-- レア名を英語に戻せないときは、PoB がレアに付ける既定の名前にする
				line = rareNameToEnglish(line) or "New Item"
			end
		elseif i == baseIndex then
			if baseEn and rarity == "Magic" then
				line = magicNameToEnglish(line, baseEn, affixes)
			else
				line = baseEn or line
			end
		end
		t_insert(out, line)
	end

	-- 本体。{ } の見出しは、続く効果文を英語にしてからモッド名を決めるので、あとで埋める
	local game = loadGameRev()
	local pendingHeader -- { index = out の位置, line = 元の行, lines = 続く効果文 (英語) }
	local function flushHeader()
		if pendingHeader then
			out[pendingHeader.index] = headerToEnglish(pendingHeader.line, affixes, pendingHeader.lines, base)
			pendingHeader = nil
		end
	end
	while lines[l] do
		local line = lines[l]
		if line == SEPARATOR then
			flushHeader()
			t_insert(out, line)
		elseif line:match("^{") then
			flushHeader()
			t_insert(out, line)
			pendingHeader = { index = #out, line = line, lines = { } }
		elseif STATUS[line] or STATUS[stripColon(line)] then
			flushHeader()
			t_insert(out, STATUS[line] or STATUS[stripColon(line)])
		elseif game.flavour[line] then
			-- フレーバーテキストは効果文ではないので落とす
		else
			local bonded = line:match("^絆:?%s*(.+)$") or line:match("^絆：%s*(.+)$")
			local bondedEn = bonded and modLineToEnglish(bonded)
			local en = bondedEn and ("Bonded: " .. bondedEn) or propertyToEnglish(line) or modLineToEnglish(line)
			if not en then
				-- 日本語が複数行にまたがる効果文は、続く行とつないで照合する
				local joined = line
				for extra = 1, 2 do
					local nextLine = lines[l + extra]
					if not nextLine or nextLine == SEPARATOR or nextLine:match("^{") then
						break
					end
					joined = joined .. "\n" .. nextLine
					en = modLineToEnglish(joined)
					if en then
						l = l + extra
						break
					end
				end
			end
			if en then
				if pendingHeader then
					t_insert(pendingHeader.lines, en)
				end
				t_insert(out, en)
			elseif (line:sub(1, 1) == "(" or line:sub(1, #PAREN_OPEN) == PAREN_OPEN) and line:find("[\128-\255]") then
				-- 用語の説明文 "(…)"。ParseRaw も読み飛ばす行なので落とす (複数行なら閉じ括弧まで)
				while lines[l] and not (lines[l]:sub(-1) == ")" or lines[l]:sub(-#PAREN_CLOSE) == PAREN_CLOSE) do
					l = l + 1
				end
			else
				-- 英語に戻せなかった行は、そのまま返す
				flushHeader()
				t_insert(out, line)
			end
		end
		l = l + 1
	end
	flushHeader()
	return t_concat(out, "\n")
end

return convert
