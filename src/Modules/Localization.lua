-- Path of Building
--
-- Module: Localization
-- UI多言語化基盤。SimpleGraphic の DrawString 系グローバル関数を透過的にフックし、
-- 翻訳テーブルにキーがあれば訳語に置き換える。
--
-- 設計方針:
--   call site (`label = "Items"` 等) は一切改変しない。上流リポジトリとのマージコンフリクトを
--   最小化するため、Lua/C++ の描画 API レイヤーで一括変換する。
--
-- 動作:
--   T("Items") → "アイテム" (ja.lua にキーがあれば訳語)
--   T("Items") → "Items"   (キーが無ければ原文をそのまま返す = 英語フォールバック)
--   T() は自動でカラーエスケープ (^7 等) を考慮し、prefix 付き/無し両方を試行する
--
-- 翻訳テーブル:
--   src/Data/Lang/<lang>.lua       : exact match (キー = 英語、値 = 訳語)
--   src/Data/Lang/<lang>_stats.lua : `#` プレースホルダ入りパターン (任意、トレード API 由来)
--   src/Data/Lang/<lang>_stats_game.lua : 同上 (任意、ゲームクライアントの stat description 由来)
--
local localization = {
	currentLang = "en",
	available = {
		{ code = "en", display = "English" },
		{ code = "ja", display = "日本語" },
	},
	tables = {},
	-- トレードサイト由来のアイテム名対応表 (name = ユニーク名, type = ベースタイプ)
	-- itemNames[lang] = { name = {...}, type = {...} } または false (対応表なし)
	itemNames = {},
	-- パターン (# 入りスタット) は言語ごとに lazy ロード
	-- patterns[lang] = { { pat = "^...$", fmt = "...", argc = N }, ... }
	patterns = {},
	-- 文字列の差し込み (@) を含む PoB 独自文言のパターン: stringPatterns[lang] = { { pat, fmt, argc, kinds }, ... }
	stringPatterns = {},
	-- パターン照合結果のメモ化 (テキスト → 訳語 or false 訳語なし)
	-- memo[lang][text] = string | false
	memo = {},
	-- ゲームクライアント由来のデータ (<lang>_game.lua): game[lang] = { flavour = {...}, skills = {...} } または false
	game = {},
	-- パッシブツリーのキーワード (<lang>_keywords.lua): keywords[lang] = { popups = {...}, lines = {...} } または false。使うときに読む
	keywords = {},
	hooked = false,
}

-- 英語スタットを Lua パターンに変換: 非英数記号をエスケープし、`#` を数値キャプチャに置換
-- 数値書式は PoE 表示に合わせる: 任意符号 + (整数 or 小数) + 桁区切りカンマ可
-- gsub 置換文字列に `%` を含めると解釈エラーになるため、関数形式で組み立てる
-- `+15`, `-3`, `200`, `1.5`, `1,000` を捕捉。PoB は正の数値に `+` を付けて描画するため、
-- API 側パターンが `#%` であっても `+15%` を受けられるよう符号を任意受理する。
-- フォーク: ユニーク一覧などロール前のアイテムは `(0-150)` `+(10-20)` のような範囲で表示されるため、
-- 括弧で囲んだ範囲もひとかたまりの数値として受理する（捕捉した文字列はそのまま訳文に埋め込む）。
-- `#-#` のように数値が `-` で続くパターンは、Lua のパターン照合が繰り返しを戻して合わせる。
local PATTERN_NUM = "([%+%-]?%(?[%d,%.%-]*%d%)?)"
-- allowString: フォーク。PoB 独自文言 (<lang>_ui) では `@` を文字列の差し込み (ダメージ種別など) として扱う
local function compilePattern(en, allowString)
	local pat = en:gsub("([%^%$%(%)%%%.%[%]%*%+%-%?])", function(c)
		return "%" .. c
	end)
	pat = pat:gsub("#", function() return PATTERN_NUM end)
	if allowString then
		pat = pat:gsub("@", function() return "(.-)" end)
	end
	return "^" .. pat .. "$"
end

-- 訳文 ja のプレースホルダを内部形式 (\0n\0) に変換
--   `#`   : 出現順に 1, 2, ... 番目の値 (トレード API 由来)
--   `{n}` : 英語側で n 番目の値 (ゲームクライアント由来。日本語は値の並び順が英語と違うことがある)
local function compileFormat(ja)
	local n = 0
	if ja:find("{%d+}") then
		return (ja:gsub("{(%d+)}", function(i)
			n = math.max(n, tonumber(i))
			return "\0" .. i .. "\0"
		end)), n
	end
	return (ja:gsub("#", function()
		n = n + 1
		return "\0" .. tostring(n) .. "\0"
	end)), n
end

-- フォーク: パターン索引用の「骨格」。数値・範囲・符号を # にそろえる。
-- 英語パターン ("+#% to ...") と表示テキスト ("+(10-20)% to ...") が同じ骨格になる。
local function skeleton(s)
	-- 色コード (^7, ^xRRGGBB) の数字は数値として扱わない。"^720" (色コード ^7 + 数値 20) のように
	-- 数値が色コードに続く行でも、英語パターン ("^7#") と同じ骨格になるようにする
	s = s:gsub("%^x%x%x%x%x%x%x", "\2"):gsub("%^%d", "\2")
	-- 数値の直後の句読点 ("by 5." "1, 2") は数値に含めない (英語パターン側の "#." "#," と同じ骨格にする)
	s = s:gsub("%d[%d,]*%.?%d*", function(num)
		return "#" .. num:match("[,%.]*$")
	end)
	-- 下限が負の範囲 ("+(-1-1) to …") は、下の符号の処理より先に 1 つの数値にまとめる
	s = s:gsub("%(%-#%-%-?#%)", "#")
	local function dropSign(prev, sign)
		if prev == "#" then
			return nil -- "#-#" (238-369) の区切りは残す
		end
		return prev .. "#"
	end
	s = s:gsub("(.?)([%+%-])#", dropSign)
	s = s:gsub("%(#%-#%)", "#")
	s = s:gsub("(.?)([%+%-])#", dropSign)
	return s
end

local function applyFormat(fmt, caps)
	return (fmt:gsub("%z(%d+)%z", function(i)
		return caps[tonumber(i)] or ""
	end))
end

function localization:LoadLanguage(lang)
	if self.tables[lang] then
		return self.tables[lang]
	end
	self.memo[lang] = {}
	if lang == "en" then
		self.tables.en = {}
		self.patterns.en = {}
		self.itemNames.en = false
		return self.tables.en
	end
	-- アイテム名対応表 (任意)。ja.lua に無いユニーク名・ベースタイプの補完に使う
	-- 生成元: tools/trade-item-names-ja/gen_trade_item_names_ja.py
	local itemNamesModule = ({ ja = "Data/TradeItemNamesJa" })[lang]
	local okn, names = false, nil
	if itemNamesModule then
		okn, names = pcall(LoadModule, itemNamesModule)
	end
	self.itemNames[lang] = okn and type(names) == "table" and type(names.name) == "table" and type(names.type) == "table" and names or false
	local ok, tbl = pcall(LoadModule, "Data/Lang/" .. lang)
	if ok and type(tbl) == "table" then
		self.tables[lang] = tbl
		-- カタリスト品質の見出し ("Quality (Attack Modifiers): +20%")。種類の英日はゲームの AlternateQualityTypes。
		-- PoB のツールチップは物理だけ "Quality (Physical): " と書くので、"Modifiers" を除いた形も足す
		if self.itemNames[lang] and type(self.itemNames[lang].qualityType) == "table" then
			for en, ja in pairs(self.itemNames[lang].qualityType) do
				for _, key in ipairs({ en, en:match("^(.+) Modifiers$") }) do
					local label = "Quality (" .. key .. "):"
					if tbl[label] == nil then
						tbl[label] = ja .. ":"
					end
				end
			end
		end
	else
		ConPrintf("Localization: 翻訳テーブル '%s' を読み込めませんでした: %s",
			lang, tostring(tbl))
		self.tables[lang] = {}
	end
	-- 追加でスタットパターン (任意) をロード
	-- フォーク: トレード API 由来 (<lang>_stats) を優先し、ゲームクライアント由来 (<lang>_stats_game) で補う。
	-- 1 万件以上あるため、数値を # に正規化した「骨格」で索引し、候補だけを Lua パターンで照合する。
	local index = {}
	local stringPatterns = {}
	local total = 0
	-- <lang>_ui: PoB 独自の文言 (計算の内訳など、手で訳したもの)。ゲーム由来の訳より優先する
	for _, suffix in ipairs({ "_ui", "_stats", "_stats_game" }) do
		local okp, patTbl = pcall(LoadModule, "Data/Lang/" .. lang .. suffix)
		if okp and type(patTbl) == "table" then
			local count = 0
			for _, e in ipairs(patTbl) do
				if type(e.en) == "string" and type(e.ja) == "string" and suffix == "_ui" and e.en:find("@") then
					-- 文字列の差し込みがあるものは骨格で索引できないので、別の一覧で順に照合する
					local fmt, argc = compileFormat(e.ja)
					local kinds = {}
					for c in e.en:gmatch("[#@]") do
						kinds[#kinds + 1] = c
					end
					-- strict: 差し込まれた文字列が全て訳せたときだけ当てる (汎用の形が関係のない英文に当たって混ざるのを防ぐ)
					stringPatterns[#stringPatterns + 1] = { pat = compilePattern(e.en, true), fmt = fmt, argc = argc, kinds = kinds, strict = e.strict }
					count = count + 1
				elseif type(e.en) == "string" and type(e.ja) == "string" then
					local fmt, argc = compileFormat(e.ja)
					local key = skeleton(e.en)
					local list = index[key]
					if not list then
						list = {}
						index[key] = list
					end
					list[#list + 1] = {
						pat = compilePattern(e.en),
						fmt = fmt,
						argc = argc,
					}
					count = count + 1
				end
			end
			total = total + count
			ConPrintf("Localization: '%s%s' から %d パターンをロード", lang, suffix, count)
		end
	end
	self.patterns[lang] = total > 0 and index or nil
	self.stringPatterns[lang] = stringPatterns	-- フォーク: ゲームクライアント由来のフレーバーテキスト・スキル名 (任意)
	local okg, gameTbl = pcall(LoadModule, "Data/Lang/" .. lang .. "_game")
	self.game[lang] = okg and type(gameTbl) == "table" and gameTbl or false
	return self.tables[lang]
end

function localization:SetLanguage(lang)
	if not lang or lang == "" then
		lang = "en"
	end
	self.currentLang = lang
	self:LoadLanguage(lang)
end

function localization:GetLanguage()
	return self.currentLang
end

-- フォーク: ユーザーが付けた名前 (ビルド名・フォルダ名など) を訳さないための印。
-- 描画時のフックは、印の付いた文字列には訳を当てず、印を取り除いてから描く。
-- 例: "mercenary" という名前のビルドが辞書の訳で「傭兵」と表示されるのを防ぐ
local RAW_MARK = "\1"
function localization:Raw(text)
	if type(text) ~= "string" or text:find(RAW_MARK, 1, true) then
		return text
	end
	return RAW_MARK .. text
end

local function stripRawMark(text)
	if type(text) == "string" and text:find(RAW_MARK, 1, true) then
		return (text:gsub(RAW_MARK, ""))
	end
	return text
end

-- 日本語の行頭に来てはいけない文字（句読点・閉じ括弧など）。直前の行にぶら下げる
local NO_LINE_START = {}
for ch in ("、。，．・：；？！ー…‥」』）］｝〉》】ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ"):gmatch("[%z\1-\127\194-\244][\128-\191]*") do
	NO_LINE_START[ch] = true
end
localization.noLineStart = NO_LINE_START -- main:WrapString の日本語折り返しでも使う

-- 幅 maxWidth に収まるよう 1 行を折り返す (日本語は空白が無いので 1 文字ずつ測る)
local function wrapJapanese(line, size, font, maxWidth, measure)
	local out = {}
	local cur = ""
	for ch in line:gmatch("[%z\1-\127\194-\244][\128-\191]*") do
		local nextLine = cur .. ch
		if cur ~= "" and not NO_LINE_START[ch] and measure(size, font, nextLine) > maxWidth then
			out[#out + 1] = cur
			cur = ch
		else
			cur = nextLine
		end
	end
	if cur ~= "" or #out == 0 then
		out[#out + 1] = cur
	end
	return out
end

-- フォーク: フレーバーテキストを訳す。id は Data/FlavourText.lua の id (= ゲームの FlavourText.Id)
-- 訳が無ければ lines (英語の行の配列) をそのまま返す。
-- 日本語は英語と改行位置が違い、改行の無い長文もあるため、size/font を渡すと
-- 英語の最も長い行の幅に合わせて折り返す（ツールチップの折り返しは空白区切りで日本語に効かない）。
-- tooltipWidth (ツールチップの最大幅) を渡すと、それを超えないようにする
-- (英語も改行の無い長文があり、英語はツールチップが空白で折り返している)
function localization:FlavourText(id, lines, size, font, tooltipWidth)
	local game = self.game[self.currentLang]
	local ja = id and game and game.flavour and game.flavour[id]
	if not ja then
		return lines
	end
	local measure = self.rawDrawStringWidth
	if not (size and font and measure) then
		return ja
	end
	self.flavourCache = self.flavourCache or {}
	local key = id .. "\0" .. size .. "\0" .. font .. "\0" .. tostring(tooltipWidth)
	if self.flavourCache[key] then
		return self.flavourCache[key]
	end
	local maxWidth = size * 20 -- 英語が短い 1 行のときに日本語を細切れにしない下限
	for _, l in ipairs(lines) do
		maxWidth = math.max(maxWidth, measure(size, font, l))
	end
	if tooltipWidth then
		-- ツールチップは maxWidth - H_PAD (12) で折り返すので、少し余裕を持たせる
		maxWidth = math.min(maxWidth, tooltipWidth - 20)
	end
	local wrapped = {}
	for _, l in ipairs(ja) do
		for _, w in ipairs(wrapJapanese(l, size, font, maxWidth, measure)) do
			wrapped[#wrapped + 1] = w
		end
	end
	self.flavourCache[key] = wrapped
	return wrapped
end

-- フォーク: ジェムのフレーバーテキストを訳す。Data/Skills の flavourText は英語の行だけで id を持たないので、
-- 英語の全文から FlavourText の id を引いて FlavourText() に渡す。訳が無ければ lines をそのまま返す
function localization:GemFlavourText(lines, size, font, tooltipWidth)
	local game = self.game[self.currentLang]
	local id = lines and game and game.gemFlavour and game.gemFlavour[table.concat(lines, "\n")]
	if not id then
		return lines
	end
	return self:FlavourText(id, lines, size, font, tooltipWidth)
end

local RADIUS_GRANT_RULES = {
	{ en = "Notable Passive Skills in Radius also grant ", ja = "範囲内のノータブルパッシブスキルは" },
	{ en = "Small Passive Skills in Radius also grant ", ja = "範囲内のスモールパッシブスキルは" },
}

-- フォーク: トレードの検索オプションが範囲ジュエルの効果文に付ける短い見出し
-- (TradeQueryGenerator が "Notable Passive Skills in Radius also grant " を "Notable: " に縮める)
local RADIUS_SHORT_RULES = {
	["Notable: "] = "ノータブル: ",
	["Small: "] = "スモール: ",
	-- アイテムのツールチップが、ルーンの絆モッドの行に付ける見出し ("Bonded: +40 to maximum Life")
	["Bonded: "] = "絆: ",
}
-- フォーク: 数値の入らない "#" を訳すときに置く仮の数値 (n 番目の "#" → 99999nn) と、それを戻すパターン
local PLACEHOLDER_NUM = "99999%02d"
local PLACEHOLDER_NUM_PAT = "99999%d%d"

-- フォーク: "Grants Skill: [Level N ]スキル名" を訳す (スキル名はゲームの ActiveSkills 由来)
local function lookupGrantsSkill(text)
	local game = localization.game[localization.currentLang]
	local name = text:match("^Grants Skill: (.+)$")
	if not (name and game and game.skills) then
		return nil
	end
	local level, skill = name:match("^Level (%d+) (.+)$")
	local ja = game.skills[skill or name]
	-- ActiveSkills に訳が無いスキル (1.0 で増えた "Demon Magus" など) は、ジェムのベースアイテム名の訳で補う
	local names = localization.itemNames[localization.currentLang]
	if not ja and names and names.type then
		ja = names.type[skill or name]
	end
	if not ja then
		return nil
	end
	return "スキルを付与: " .. (level and ("レベル" .. level .. " ") or "") .. ja
end

-- フォーク: PoB がパッシブ名を差し込んで組み立てる効果文 (ゲームの基本形の訳にパッシブ名を付ける)
local PASSIVE_NAME_RULES = {
	{
		pat = "^Passives in radius of (.+) can be Allocated without being connected to your tree$",
		ja = "%sの範囲内のパッシブはツリーと繋げることなく割り当てることができる",
	},
}
local function lookupPassiveNameRule(text)
	local game = localization.game[localization.currentLang]
	if not (game and game.passives) then
		return nil
	end
	for _, rule in ipairs(PASSIVE_NAME_RULES) do
		local name = text:match(rule.pat)
		if name and game.passives[name] then
			return rule.ja:format(game.passives[name])
		end
	end
	return nil
end

-- フォーク: 接辞名 (「蛮人の」など。ゲームの Mods 由来、アイテム名対応表の affix / affixByMod)。
-- 接辞名は "Heavy" や "Divine" のような一般の語が多いので、ふつうの訳の表には入れず、接辞名が来ると
-- 分かっている場所 (mod の選択肢、接辞のツールチップ、マジックアイテムの名前) だけで引く。
-- 同じ英語名でもモッドによって日本語名が違うものがあるので ("Flaming" は「燃え立つ」と「炎の」)、
-- モッドが分かるときはモッドで、分からないときは「名前 + 効果文」や候補プールで絞り、最後に多数派で引く
local affixIndexes = { }
local function getAffixIndex()
	local lang = localization.currentLang
	local index = affixIndexes[lang]
	if index ~= nil then
		return index or nil
	end
	local names = localization.itemNames[lang]
	if not (names and type(names.affix) == "table") then
		affixIndexes[lang] = false
		return nil
	end
	if not (data and data.itemMods and data.itemBases) then
		return nil -- モッドデータの読み込み前。次に呼ばれたときに作る
	end
	local byModId = type(names.affixByMod) == "table" and names.affixByMod or { }
	index = {
		names = names.affix,
		byMod = { },   -- モッドの表 → 日本語名
		byLabel = { }, -- 英語名 .. "\n" .. 効果文を "/" でつないだもの → 日本語名
		byPool = { },  -- 候補プール (data.itemMods の各区分) → 英語名 → 日本語名
		kinds = { },   -- 英語名 → { Prefix = true, Suffix = true }
	}
	for _, pool in pairs(data.itemMods) do
		if type(pool) == "table" then
			local poolVotes = { }
			for modId, mod in pairs(pool) do
				local affix = type(mod) == "table" and mod.affix
				local ja = type(affix) == "string" and (byModId[modId] or names.affix[affix])
				if ja then
					index.byMod[mod] = ja
					-- 名前も効果文も同じで日本語名だけ違うモッドが少しある。そのときは多数派にする
					local labelKey = affix .. "\n" .. table.concat(mod, "/")
					local seen = index.byLabel[labelKey]
					index.byLabel[labelKey] = (seen and seen ~= ja) and names.affix[affix] or ja
					if mod.type then
						index.kinds[affix] = index.kinds[affix] or { }
						index.kinds[affix][mod.type] = true
					end
					poolVotes[affix] = poolVotes[affix] or { }
					poolVotes[affix][ja] = (poolVotes[affix][ja] or 0) + 1
				end
			end
			local poolNames = { }
			for affix, votes in pairs(poolVotes) do
				-- プールの中でも割れるときは、全体の多数派がその中にあればそれを、無ければ一番多いものを使う
				local best, bestCount
				for ja, count in pairs(votes) do
					if ja == names.affix[affix] then
						best = ja
						break
					elseif not best or count > bestCount or (count == bestCount and ja < best) then
						best, bestCount = ja, count
					end
				end
				poolNames[affix] = best
			end
			index.byPool[pool] = poolNames
		end
	end
	affixIndexes[lang] = index
	return index
end

-- mod の選択肢 ("接辞名   ^8[効果文/効果文]") の接辞名。stats は角括弧の中身
local function lookupAffixLabel(name, stats)
	local index = getAffixIndex()
	if not index then
		return nil
	end
	return (stats and index.byLabel[name .. "\n" .. stats]) or index.names[name]
end

-- マジックアイテムの名前 ("Bubbling Ultimate Life Flask of the Abundant") を訳す。
-- 英語は「接頭辞 ベース名 接尾辞」、日本語は「接頭辞 接尾辞 ベース名」の順 (ゲームの MagicNamePrefixSuffix)。
-- ベース名の前がそのまま接頭辞の名前、後ろがそのまま接尾辞の名前のときだけ訳す
local function lookupMagicName(tbl, text)
	if #text > 90 or not text:find(" ", 1, true) or text:find("[^%a '%-]") then
		return nil
	end
	local index = getAffixIndex()
	local names = localization.itemNames[localization.currentLang]
	if not (index and names) then
		return nil
	end
	local words = { }
	for word in text:gmatch("%S+") do
		words[#words + 1] = word
	end
	-- ベース名は長く取れるものから試す (接辞が 1 つは付くので、全部の語がベース名になることはない)
	for len = #words - 1, 1, -1 do
		for first = 1, #words - len + 1 do
			local baseName = table.concat(words, " ", first, first + len - 1)
			local base = names.type[baseName] and data.getItemBase(baseName)
			if base then
				local pool = (base.subType and data.itemMods[base.type .. base.subType]) or data.itemMods[base.type] or data.itemMods.Item
				local poolNames = index.byPool[pool] or { }
				local function affixJa(from, to, kind)
					if from > to then
						return ""
					end
					local affix = table.concat(words, " ", from, to)
					local ja = index.kinds[affix] and index.kinds[affix][kind] and (poolNames[affix] or index.names[affix])
					return ja and (ja .. " ") or nil
				end
				local prefixJa = affixJa(1, first - 1, "Prefix")
				local suffixJa = affixJa(first + len, #words, "Suffix")
				if prefixJa and suffixJa then
					return prefixJa .. suffixJa .. (tbl[baseName] or names.type[baseName])
				end
			end
		end
	end
	return nil
end

-- フォーク: レアアイテムの名前 ("Grim Shell")。ゲームと同じく「前の語 + 後ろの語」を空白なしでつなぐ (「容赦ない殻」)。
-- どちらも "Storm" や "Song" のような一般の語なので、ふつうの訳の表には入れず、レア名が来ると分かっている
-- 場所 (装備のベース名の前に付く名前、ツールチップの題名) だけで引く。
-- ゲームの単語表に無い名前 (自分で付けた名前など) は nil を返す
local function lookupRareName(text)
	local names = localization.itemNames[localization.currentLang]
	if not (names and type(names.rarePrefix) == "table" and type(names.rareSuffix) == "table") then
		return nil
	end
	local first, second = text:match("^(%S+) (%S+)$")
	local prefixJa = first and names.rarePrefix[first]
	local suffixJa = prefixJa and names.rareSuffix[second]
	return suffixJa and (prefixJa .. suffixJa) or nil
end

-- アイテム名の翻訳 (ja.lua の完全一致で訳せなかった場合の補完)
-- 1. ユニーク名・ベースタイプ単体: アイテム名対応表で引く
-- 2. "名前, ベースタイプ" (アイテム一覧・装備スロットの表記): ベースタイプが既知の場合のみ対象とし、
--    名前はユニーク名とレア名 (ゲームの単語表にあるもの) なら訳し、訳せないものは英語のまま残す
local lookup -- 下で定義する (アイテム名の前に付く見出しを訳すのに使う)
local function lookupItemName(tbl, text)
	local names = localization.itemNames[localization.currentLang]
	if not names then
		return nil
	end
	local hit = names.name[text] or names.type[text]
	if hit then
		return hit
	end
	local title, baseName = text:match("^(.+), ([^,]+)$")
	if title and names.type[baseName] then
		-- 名前の前に色コードや見出しが付く形 ("^xAF6025名前, ベース"、"Weapon 1: ^xAF6025名前, ベース") は、
		-- 最後の色コードまでを見出しとして別に訳し、その後ろを名前として引く
		local head, bare = title:match("^(.*%^x%x%x%x%x%x%x)(.-)$")
		if not head then
			head, bare = title:match("^(.*%^%d)(.-)$")
		end
		if head and bare ~= "" then
			title = bare
			head = lookup(head)
		else
			head = ""
		end
		-- "スキル名, スキル名, …" のような名前の列挙 (計算タブのオーラ・呪いの一覧など) も同じ形で届くので、
		-- 前半がベースタイプ (ジェム名) や列挙のときも訳す
		local titleJa = tbl[title] or names.name[title] or names.type[title]
		-- レア名は、後ろが装備のベース名のときだけ引く (ジェム名の列挙などを巻き込まないため)
		if not titleJa and data and data.getItemBase and data.getItemBase(baseName) then
			titleJa = lookupRareName(title)
		end
		if not titleJa and title:find(", ", 1, true) then
			titleJa = lookupItemName(tbl, title)
		end
		-- 列挙の先頭に見出しが付く形 ("Aura/Buff Skills: スキル名, スキル名") は、先頭の要素を見出しごと訳す
		if not titleJa and title:find(": ", 1, true) then
			-- 見出しが訳せないもの ("You do not have enough Mana to use: スキル名, …" のような文) は列挙ではないので、
			-- ここでは訳さず、後の文のパターンに任せる
			local heading = title:match("^(.-): ")
			if heading and lookup(heading) == heading then
				return nil
			end
			local tr = lookup(title)
			if tr ~= title then
				titleJa = tr
			end
		end
		-- 名前が訳せず、全体が PoB 独自の文のパターン ("You do not meet the Strength requirement of @") に
		-- 当たるときは、アイテム名ではなく文として後の規則に任せる
		if not titleJa then
			for _, p in ipairs(localization.stringPatterns[localization.currentLang] or {}) do
				if text:match(p.pat) then
					return nil
				end
			end
		end
		return head .. (titleJa or title) .. ", " .. (tbl[baseName] or names.type[baseName])
	end
	return nil
end

-- フォーク: パッシブ名 (ゲームの PassiveSkills 由来)。内訳の発生源やツリーのノード名に使う
local function lookupPassiveName(text)
	local game = localization.game[localization.currentLang]
	return game and game.passives and game.passives[text]
end

-- フォーク: ジェムの説明文・タグ・サポートの分類 (ゲームの GemEffects / ActiveSkills / GemTags / SupportGemFamily 由来)
local function lookupGameString(text)
	local game = localization.game[localization.currentLang]
	return game and game.strings and game.strings[text]
end

-- フォーク: "Attack, AoE, Melee" のようなタグの列挙。全ての要素が訳せるときだけ訳す
local function lookupTagList(tbl, text)
	if not text:find(", ") then
		return nil
	end
	local parts = {}
	for part in (text .. ", "):gmatch("(.-), ") do
		local tr = tbl[part] or lookupGameString(part)
		if not tr then
			return nil
		end
		parts[#parts + 1] = tr
	end
	return table.concat(parts, "、")
end

-- フォーク: 計算の内訳のメモ欄は、スキルの種類や条件を "Attack / Projectile" のように " / " でつないで並べる。
-- 全ての要素が訳せるときだけ訳す
local function lookupSlashList(tbl, text)
	if not text:find(" / ", 1, true) then
		return nil
	end
	local parts = {}
	for part in (text .. " / "):gmatch("(.-) / ") do
		local tr = tbl[part] or lookupGameString(part)
		if not tr then
			return nil
		end
		parts[#parts + 1] = tr
	end
	return table.concat(parts, " / ")
end

-- フォーク: スキル名 (ゲームの ActiveSkills 由来)。ジェムではないスキル (アセンダンシーが付与するものなど) は
-- アイテム名の対応表に無いので、設定タブの見出しなどで使う
local function lookupSkillName(text)
	local game = localization.game[localization.currentLang]
	return game and game.skills and game.skills[text]
end

-- フォーク: 名前をモッドの ID から機械的に作っているユニークの、種類の選択肢 ("Prefix Damage Gained As Cold"、"Kulemak 3"。
-- Data/Uniques/Special/Generated.lua)。名前からは中身が分かりにくく、公式の訳も無いので、その種類で付く効果文の訳を出す。
-- 選択肢の名前そのものは、保存データや内部の比較で使うので英語のまま変えない
local MOD_NAMED_VARIANT_UNIQUES = { ["Heart of the Well"] = true, ["Loreweave"] = true, ["Grip of Kulemak"] = true }
local variantLines -- 英語の選択肢の名前 → 効果文 (英語) の並び
local function getVariantLines()
	if variantLines then
		return variantLines
	end
	if not (data and data.uniques and data.uniques.generated) then
		return nil -- データの読み込み前。次に呼ばれたときに作る
	end
	variantLines = { }
	for _, raw in ipairs(data.uniques.generated) do
		if MOD_NAMED_VARIANT_UNIQUES[raw:match("^[^\n]+")] then
			local names = { }
			for line in raw:gmatch("[^\n]+") do
				local name = line:match("^Variant: (.+)$")
				local id, stat = line:match("^{variant:(%d+)}(.+)$")
				if name then
					names[#names + 1] = name
				elseif id then
					name = names[tonumber(id)]
					variantLines[name] = variantLines[name] or { }
					table.insert(variantLines[name], (stat:gsub("^{[^}]*}", "")))
				end
			end
		end
	end
	return variantLines
end

-- 効果文を 1 行につないで返す。1 行でも訳せなければ nil
local function joinVariantLines(lines)
	local text
	for i, line in ipairs(lines) do
		local lineJa = lookup(line)
		if lineJa == line then
			return nil
		end
		if not text then
			text = lineJa
		elseif line:find("^[%l%s]") or lines[i - 1]:find("[%s:,]$") then
			-- 1 つの効果文が途中で折り返されている。日本語で条件が 2 行目に来るもの ("…を倒した時に") は前に出す
			if lineJa:find("時に$") then
				text = lineJa .. text
			else
				text = text .. (lines[i - 1]:find(",$") and "、" or "") .. lineJa
			end
		else
			text = text .. " / " .. lineJa
		end
	end
	return text
end

-- 選択肢の表示名。欄に収まるよう、ja.lua に短い表記 ("variant:<英語の名前>") があればそれを使い、無ければ効果文の文末だけを縮める
local function lookupVariantLabel(tbl, text)
	local index = getVariantLines()
	local lines = index and index[text]
	if not lines then
		return nil
	end
	local label = tbl["variant:" .. text] or tbl["variant:" .. text:gsub(" Big Range$", "")]
	if label then
		local ranges = { }
		for range in table.concat(lines, "\n"):gmatch("%([%d%.%-]+%)") do
			ranges[#ranges + 1] = range
		end
		label = label:gsub("{(%d)}", function(n)
			return ranges[tonumber(n)]
		end)
	else
		label = joinVariantLines(lines)
		if not label then
			return nil
		end
		for _, verb in ipairs({ "増加", "減少", "上昇", "低下" }) do
			label = label:gsub("が(%(?[%d%.%-]+%)?%%" .. verb .. ")する", "%1")
		end
		label = label:gsub("獲得する$", "獲得"):gsub("回復する$", "回復")
	end
	-- 同じ効果が接頭辞と接尾辞の両方にあるので、どちらかを残す。アビスの君主の名前も、選べる組を見分けるために残す
	local group = text:match("^(%a+) ")
	if group == "Prefix" or group == "Suffix" or group == "Amanamu" or group == "Kurgal" or group == "Ulaman" then
		label = lookup(group) .. ": " .. label
	end
	return label
end

-- 選択肢の名前から、縮めていない効果文 (訳したもの) を引く。効果文を表示名にしている選択肢でなければ nil
function localization:GetVariantEffect(name)
	local index = self.currentLang ~= "en" and getVariantLines()
	return index and index[name] and joinVariantLines(index[name])
end

-- 完全一致 → アイテム名 → パッシブ名 → ジェムの文字列 → スキル名 → タグの列挙 → マジックアイテムの名前の順に引く
local function lookupCore(tbl, text)
	return tbl[text] or lookupItemName(tbl, text) or lookupPassiveName(text) or lookupGameString(text) or lookupSkillName(text) or lookupTagList(tbl, text)
		or lookupSlashList(tbl, text) or lookupMagicName(tbl, text)
end

-- 翻訳ルックアップの本体
-- 1. 完全一致 (ja.lua) とアイテム名 (対応表) を試す
-- 2. 先頭・末尾のカラーエスケープ (^[0-9] または ^x[0-9A-F]{6}) を剥がして再試行
--    ツールチップの折り返し行は末尾に "^7" が付くため、末尾も剥がす
-- 3. スタットパターンのうち骨格 (数値を # にしたもの) が同じ候補を照合 (結果は memo にキャッシュ)
-- 4. 範囲ジュエルの「… in Radius also grant <効果文>」は中身を訳して組み立てる
function lookup(text)
	local lang = localization.currentLang
	local tbl = localization.tables[lang]
	if not tbl or type(text) ~= "string" then
		return text
	end
	if text:find(RAW_MARK, 1, true) then
		return text -- 訳さない (印は描画時のフックが取り除く)
	end
	local hit = tbl[text]
	if hit then
		return hit
	end
	local memo = localization.memo[lang]
	local m = memo[text]
	if m ~= nil then
		return m or text
	end
	-- カラーエスケープを剥がして再試行
	-- 形式: ^N (Nは0-9) または ^xRRGGBB (RGBは16進6桁)
	local prefix, rest = text:match("^(%^x%x%x%x%x%x%x)(.*)$")
	if not prefix then
		prefix, rest = text:match("^(%^%d)(.*)$")
	end
	local body = rest or text
	-- フォーク: 未対応 mod の行は末尾に main.notSupportedTooltipText (" ^8(Not supported in PoB yet)") が
	-- 連結されて 1 つの文字列になっているため、外して本文だけ照合し、訳したあとに付け直す
	-- ツールチップは折り返し時に末尾へ "^7" を足すので、末尾の色コードを先に外してから判定する
	local suffix
	local trimmed, s = body:match("^(.-)(%^x%x%x%x%x%x%x)$")
	if not trimmed then
		trimmed, s = body:match("^(.-)(%^%d)$")
	end
	if trimmed and trimmed ~= "" then
		body, suffix = trimmed, s
	end
	local nsBody = body:match("^(.-) %^8%(Not supported in PoB yet%)$")
	if nsBody then
		body = nsBody
		suffix = " ^8(PoB未対応)" .. (suffix or "")
	end
	hit = lookupCore(tbl, body) or lookupGrantsSkill(body) or lookupPassiveNameRule(body) or lookupVariantLabel(tbl, body)
	if hit then
		hit = (prefix or "") .. hit .. (suffix or "")
		memo[text] = hit
		return hit
	end

	-- フォーク: mod の選択肢は "接辞名   ^8[効果文/効果文]" の形で描かれる (後ろに丸括弧の注記が付くこともある)。
	-- 接辞名は専用の表で訳し、角括弧から後ろはふつうに訳す。接辞でない名前 (エッセンスなど) は下の規則に任せる
	local affixName, affixRest = body:match("^([^%^%[]+)   (%^8%[.+)$")
	if affixName then
		local nameJa = lookupAffixLabel(affixName, affixRest:match("^%^8%[(.*)%]"))
		if nameJa then
			local result = (prefix or "") .. nameJa .. "   " .. lookup(affixRest) .. (suffix or "")
			memo[text] = result
			return result
		end
	end

	-- スタットパターン照合: 骨格が同じ候補だけを照合する
	-- (ゲーム由来パターンには数字を含まない効果文もあるため、数字の有無では絞らない)
	local index = localization.patterns[lang]
	local pats = index and index[skeleton(body)]
	if pats then
		-- カラーエスケープを剥がした形でマッチさせ、ヒットしたら prefix/suffix を戻す
		local target = body
		for i = 1, #pats do
			local p = pats[i]
			if p.argc == 1 then
				local a = target:match(p.pat)
				if a then
					local result = (prefix or "") .. applyFormat(p.fmt, { a }) .. (suffix or "")
					memo[text] = result
					return result
				end
			else
				-- 多引数: gmatch ではなく match で複数キャプチャを受け取る
				local caps = { target:match(p.pat) }
				if caps[1] then
					local result = (prefix or "") .. applyFormat(p.fmt, caps) .. (suffix or "")
					memo[text] = result
					return result
				end
			end
		end
	end
	-- フォーク: アイテムのクラフト欄の接辞プルダウンは、複数行のモッドを "/" でつないで並べる
	-- ("#% increased Armour/+# to maximum Life")。効果文らしいもの (数値か "#" を含む) に限り、
	-- 区切りごとに訳す。訳せない区切りが 1 つでもあれば、全体を英語のままにする
	if body:find("/", 1, true) and body:find("[#%d]") then
		local parts = { }
		for part in (body .. "/"):gmatch("(.-)/") do
			local partJa = part ~= "" and lookup(part) or part
			if partJa == part then
				parts = nil
				break
			end
			parts[#parts + 1] = partJa
		end
		if parts and #parts > 1 then
			local result = (prefix or "") .. table.concat(parts, "/") .. (suffix or "")
			memo[text] = result
			return result
		end
	end
	-- フォーク: トレードの検索オプションは、効果文を数値の入らない "#" のまま並べる ("#% increased Physical Damage")。
	-- パターンは "#" の位置に数値があることを前提にしているので、仮の数値に置き換えて訳し、訳文で "#" に戻す
	if body:find("#", 1, true) then
		local n = 0
		local probe = body:gsub("#", function()
			n = n + 1
			return PLACEHOLDER_NUM:format(n)
		end)
		local tr = lookup(probe)
		if tr ~= probe then
			local result = (prefix or "") .. (tr:gsub(PLACEHOLDER_NUM_PAT, "#")) .. (suffix or "")
			memo[text] = result
			return result
		end
	end
	-- フォーク: 同じ検索オプションの、並び替えの重みの行 ("1.00: Full DPS")。ステータス名を訳す
	local weight, statName = body:match("^(%d+%.%d%d): (.+)$")
	if weight then
		local nameJa = lookup(statName)
		if nameJa ~= statName then
			local result = (prefix or "") .. weight .. ": " .. nameJa .. (suffix or "")
			memo[text] = result
			return result
		end
	end
	-- フォーク: 同じ検索オプションは、範囲ジュエルの効果文を "Notable: <効果文>" のように縮めて並べる
	for en, ja in pairs(RADIUS_SHORT_RULES) do
		if body:sub(1, #en) == en then
			local inner = body:sub(#en + 1)
			local innerJa = lookup(inner)
			if innerJa ~= inner then
				local result = (prefix or "") .. ja .. innerJa .. (suffix or "")
				memo[text] = result
				return result
			end
			break
		end
	end
	-- フォーク: 範囲ジュエルの「(Notable|Small) Passive Skills in Radius also grant <効果文>」は
	-- ゲーム内でも効果文を差し込んで組み立てられるため、中身を訳して同じ形にする
	for _, rule in ipairs(RADIUS_GRANT_RULES) do
		if body:sub(1, #rule.en) == rule.en then
			local inner = body:sub(#rule.en + 1)
			local innerJa = lookup(inner)
			if innerJa ~= inner then
				local result = (prefix or "") .. rule.ja .. innerJa .. "も付与する" .. (suffix or "")
				memo[text] = result
				return result
			end
			break
		end
	end
	-- フォーク: 文字列の差し込み (@) を含む PoB 独自文言。差し込まれた文字列 (ダメージ種別など) も訳す
	for _, p in ipairs(localization.stringPatterns[lang] or {}) do
		local caps = { body:match(p.pat) }
		if caps[1] then
			local untranslated = false
			for i, kind in ipairs(p.kinds) do
				if kind == "@" and caps[i] then
					local tr = lookup(caps[i])
					if tr == caps[i] and caps[i]:find("%a") then
						untranslated = true
					end
					caps[i] = tr
				end
			end
			if not (p.strict and untranslated) then
				local result = (prefix or "") .. applyFormat(p.fmt, caps) .. (suffix or "")
				memo[text] = result
				return result
			end
		end
	end
	-- フォーク: 見出しは "名前:" のように末尾にコロンを付けて描かれることが多いので、外して訳し直す
	if #body > 1 and body:sub(-1) == ":" then
		local core = body:sub(1, -2)
		local tr = lookup(core)
		if tr ~= core then
			local result = (prefix or "") .. tr .. ":" .. (suffix or "")
			memo[text] = result
			return result
		end
	end
	-- フォーク: トーストなどは複数行を 1 つの文字列で描くので、行ごとに訳して組み立て直す
	if body:find("\n", 1, true) then
		local changed = false
		local out = {}
		for line in (body .. "\n"):gmatch("(.-)\n") do
			local tr = lookup(line)
			if tr ~= line then
				changed = true
			end
			out[#out + 1] = tr
		end
		if changed then
			local result = (prefix or "") .. table.concat(out, "\n") .. (suffix or "")
			memo[text] = result
			return result
		end
	end
	-- フォーク: 計算の内訳などは "x 1.20 ^8(increased/reduced)" のように途中に色コードや字下げを含む。
	-- 色コード・タブで区切った各部分を前後の空白を除いて訳し、組み立て直す
	if body:find("%^x%x%x%x%x%x%x") or body:find("%^%d") or body:find("^%s") or body:find("%s$") then
		local changed = false
		local out = {}
		local pos = 1
		local len = #body
		while pos <= len do
			local s, e = body:find("%^x%x%x%x%x%x%x", pos)
			local s2, e2 = body:find("%^%d", pos)
			local s3, e3 = body:find("\t", pos)
			-- 最も手前の区切りを選ぶ
			local cs, ce = s, e
			for _, c in ipairs({ { s2, e2 }, { s3, e3 } }) do
				if c[1] and (not cs or c[1] < cs) then
					cs, ce = c[1], c[2]
				end
			end
			local seg = body:sub(pos, (cs or len + 1) - 1)
			local lead, core, trail = seg:match("^(%s*)(.-)(%s*)$")
			if core ~= "" and core ~= body then
				local tr = lookup(core)
				if tr ~= core then
					changed = true
					seg = lead .. tr .. trail
				end
			end
			out[#out + 1] = seg
			if not cs then
				break
			end
			out[#out + 1] = body:sub(cs, ce)
			pos = ce + 1
		end
		if changed then
			local result = (prefix or "") .. table.concat(out) .. (suffix or "")
			memo[text] = result
			return result
		end
	end
	-- フォーク: mod の選択肢は "接辞名   ^8[効果文/効果文]" の形で描かれるので、角括弧の中を訳す。
	-- 複数の効果文は "/" で区切られている。区切った全部が訳せるときだけ訳す (一部だけ訳して混ざるのを避ける)
	-- 冒涜・エッセンス・感情の選択肢は、角括弧の後ろに " (Suffix) (Desecrated)" のような丸括弧の注記が付く。
	-- 注記が付いていても角括弧の中を訳し、注記の語も訳す
	local inner, tail = body:match("^%[(.+)%]([ %(%)%a%-]*)$")
	if inner and tail ~= "" and tail:gsub("%s*%b()", "") ~= "" then
		inner = nil
	end
	if inner then
		local tailJa = tail:gsub("%(([^%(%)]+)%)", function(word)
			return "(" .. lookup(word) .. ")"
		end)
		local innerJa = lookup(inner)
		if innerJa == inner and inner:find("/", 1, true) then
			local parts = {}
			for part in (inner .. "/"):gmatch("(.-)/") do
				local tr = lookup(part)
				if tr == part then
					parts = nil
					break
				end
				parts[#parts + 1] = tr
			end
			if parts then
				innerJa = table.concat(parts, "/")
			end
		end
		if innerJa ~= inner or tailJa ~= tail then
			local result = (prefix or "") .. "[" .. innerJa .. "]" .. tailJa .. (suffix or "")
			memo[text] = result
			return result
		end
	end
	-- フォーク: 選択肢が複数あるノードの切り替えのプルダウンは、同じ名前の選択肢を "名前: 効果文; 効果文" の形で並べる
	-- (名前にも ": " が入ることがある: "Target: Cadigan's Forge: ...")。名前と全ての効果文が訳せるときだけ訳す
	local colonPos = 1
	while true do
		local s, e = body:find(": ", colonPos, true)
		if not s then
			break
		end
		local optName, optStats = body:sub(1, s - 1), body:sub(e + 1)
		local nameJa = lookup(optName)
		if nameJa ~= optName and optStats ~= "" then
			local parts = {}
			for part in (optStats .. "; "):gmatch("(.-); ") do
				local tr = part ~= "" and lookup(part) or part
				if tr == part then
					parts = nil
					break
				end
				parts[#parts + 1] = tr
			end
			if parts then
				local result = (prefix or "") .. nameJa .. ": " .. table.concat(parts, "; ") .. (suffix or "")
				memo[text] = result
				return result
			end
		end
		colonPos = e + 1
	end
	-- ノーヒット記録: 次回以降同じ text で照合し直さないよう false を残す
	if index then
		memo[text] = false
	end
	return text
end

-- グローバル翻訳関数（フォーマット文字列等で明示的に呼ぶ用）
-- context: フォーク。同じ英語が場所によって別の意味になるとき、呼び出し側が場所の名前を渡す。
-- 訳は ja.lua の ["場所:英語"] に書く (例: 検索の実行ボタンの "Execute" は、サポートジェムの「処刑」と同じつづり)。
-- その場所の訳が無ければ、ふつうに英語から引く
function T(key, context)
	if key == nil then
		return ""
	end
	if context then
		local tbl = localization.tables[localization.currentLang]
		local hit = tbl and tbl[context .. ":" .. key]
		if hit then
			return hit
		end
	end
	return lookup(key)
end

-- フォーク: モッドの接辞名 (mod.affix) の訳。mod は data.itemMods のモッドの表。
-- 訳が無いとき・日本語表示でないときは、英語の名前をそのまま返す
function TAffix(mod)
	if type(mod) ~= "table" then
		return mod
	end
	local index = getAffixIndex()
	return index and (index.byMod[mod] or index.names[mod.affix]) or mod.affix
end

local function getKeywords()
	local lang = localization.currentLang
	if localization.keywords[lang] == nil then
		local ok, tbl = false, nil
		if lang ~= "en" then
			ok, tbl = pcall(LoadModule, "Data/Lang/" .. lang .. "_keywords")
		end
		localization.keywords[lang] = ok and type(tbl) == "table" and tbl or false
	end
	return localization.keywords[lang]
end

-- フォーク: キーワードの見出しと説明 (data.keywordPopups と同じ形)。訳が無ければ英語のものを返す
function localization:KeywordPopup(id)
	local tbl = getKeywords()
	return tbl and tbl.popups[id] or data.keywordPopups[id]
end

-- フォーク: 日本語の説明文の下線の位置 { [行] = { { from, to, Id }, ... } }。
-- 日本語は語の切れ目に空白が無く、語で探すと「発火」の「火」にまで当たるので、公式の印の位置をそのまま使う。
-- 英語の説明を出すときは nil (語で探す)
function localization:KeywordRanges(id)
	local tbl = getKeywords()
	local popup = tbl and tbl.popups[id]
	if not popup then
		return
	end
	local ranges = { }
	for line in (popup.description:gsub("<[^>]+>{([^}]+)}", "%1") .. "\n"):gmatch("([^\n]*)\n") do
		local text, spans, pos = "", { }, 1
		for from, mark, to in line:gmatch("()%[([^%[%]]+)%]()") do
			local markId, shown = mark:match("^([^|]+)|?(.*)$")
			shown = shown ~= "" and shown or markId
			text = text .. line:sub(pos, from - 1)
			if markId ~= id then
				spans[#spans + 1] = { #text + 1, #text + #shown, markId }
			end
			text = text .. shown
			pos = to
		end
		ranges[text .. line:sub(pos)] = spans
	end
	return ranges
end

-- フォーク: 効果文の行 (英語) を訳したときに下線を引く語。keywords は { [英語の語] = キーワードの Id }。
-- 訳文のどの語がキーワードかは公式の日本語版の印から行ごとに持っている。印の無い行 (新しい効果文など) は、
-- 行に出てくるキーワードの見出しの訳で探す
function localization:KeywordsForLine(keywords, line)
	local tbl = getKeywords()
	-- キーワードの説明文は初めから日本語で、語も日本語で渡される
	if not (keywords and tbl) or line:find("[\227-\233]") then
		return keywords
	end
	local plain = StripEscapes(line):gsub("%s*%(Not supported in PoB yet%)%s*$", "")
	local words = tbl.lines[(plain:gsub("[%+%-]?%d[%d%.,]*", "#"))]
	if words then
		return words
	end
	words = { }
	for word, id in pairs(keywords) do
		words[word] = id
		if tbl.popups[id] and plain:find(word, 1, true) then
			words[tbl.popups[id].name] = id
		end
	end
	return words
end

-- フォーク: モッドのタグ (mod.modTags) を並べた文字列。日本語表示では、ゲームと同じく表示名のあるタグだけを
-- 日本語で並べる (physical_damage などの内部用のタグは出さない。全て内部用なら空文字列)。
-- 日本語表示でないときは、これまでどおり Id をそのまま並べる
function TModTags(tags)
	local game = localization.game[localization.currentLang]
	if not (game and game.modTags) then
		return table.concat(tags, ", ")
	end
	local parts = { }
	for _, tag in ipairs(tags) do
		local ja = game.modTags[tag]
		if ja then
			parts[#parts + 1] = ja
		end
	end
	return table.concat(parts, "、")
end

-- フォーク: レアアイテムの名前 (item.title) の訳。ツールチップの題名のように、名前だけを描く場所で使う。
-- 訳が無いとき (ゲームの単語表に無い名前)・日本語表示でないときは、渡された名前をそのまま返す
function TRareName(title)
	if type(title) ~= "string" then
		return title
	end
	return lookupRareName(title) or title
end

-- フォーク: 検索用。検索語 searchStr に日本語 (非 ASCII) が含まれるときだけ、text の訳文を
-- 色コード抜き・小文字にして返す。訳が無いとき・英語の検索語のときは nil を返す。
-- 検索はデータの英語の原文と照合しているので (訳は描画時に当てるだけ)、日本語の検索語は
-- 表示中の訳文とも照合する。英語の検索語では訳を引かないので、これまでの動きも速さも変わらない
function TSearch(text, searchStr)
	if type(text) ~= "string" or type(searchStr) ~= "string" or not searchStr:find("[\128-\255]") then
		return nil
	end
	local translated = lookup(text)
	if translated == text then
		return nil
	end
	return (stripRawMark(translated):gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", ""):lower())
end

-- フォーク: 日本語版クライアントでコピーしたアイテム文 (Ctrl+C / Ctrl+Alt+C) を、Item:ParseRaw が読める
-- 英語のアイテム文に直して返す。日本語のアイテム文でなければ、渡された文字列をそのまま返す。
-- Item の生成は起動時のユニーク全件やビルドの読み込みでも通るので、非 ASCII と「レアリティ」が
-- 無ければ何もせずに返し、変換の本体 (Modules/LocalizationItemText) は初めて必要になったときに読み込む
local itemTextConverter
local itemTextLast = { }
function TItemText(raw)
	if type(raw) ~= "string" or not raw:find("[\128-\255]") or not raw:find("レアリティ", 1, true) then
		return raw
	end
	if itemTextLast.raw == raw then
		return itemTextLast.result
	end
	if itemTextConverter == nil then
		local ok, converter = pcall(LoadModule, "Modules/LocalizationItemText", localization)
		itemTextConverter = ok and type(converter) == "function" and converter or false
		if not itemTextConverter then
			ConPrintf("Localization: アイテム文の変換を読み込めませんでした: %s", tostring(converter))
		end
	end
	local result = raw
	if itemTextConverter then
		-- 変換の失敗でアイテムの作成そのものを止めない (元の文字列のまま ParseRaw に渡す)
		local ok, converted = pcall(itemTextConverter, raw)
		if ok and type(converted) == "string" then
			result = converted
		elseif not ok then
			ConPrintf("Localization: アイテム文の変換に失敗しました: %s", tostring(converted))
		end
	end
	-- 入力欄に日本語のアイテム文が残っている間は毎フレーム呼ばれるので、直前の結果を覚えておく
	itemTextLast.raw, itemTextLast.result = raw, result
	return result
end

-- DrawString 系グローバル関数をフック
-- 静的ラベルは call site 改変なしで自動翻訳される
function localization:InstallDrawStringHooks()
	if self.hooked then
		return
	end
	self.hooked = true

	-- DrawString(x, y, align, size, font, text, ...)
	if type(DrawString) == "function" then
		local _DrawString = DrawString
		DrawString = function(x, y, align, size, font, text, ...)
			return _DrawString(x, y, align, size, font, stripRawMark(lookup(text)), ...)
		end
	end

	-- DrawStringWidth(size, font, text)
	-- 訳語と原文で文字列幅が変わるため、フックして整合性を保つ
	if type(DrawStringWidth) == "function" then
		local _DrawStringWidth = DrawStringWidth
		-- フォーク: 訳を通さずに幅を測る（フレーバーテキストの折り返しで部分文字列を測るため。memo を増やさない）
		self.rawDrawStringWidth = function(size, font, text, ...)
			return _DrawStringWidth(size, font, stripRawMark(text), ...)
		end
		DrawStringWidth = function(size, font, text, ...)
			return _DrawStringWidth(size, font, stripRawMark(lookup(text)), ...)
		end
	end

	-- DrawStringCursorIndex(size, font, text, curX, curY)
	-- テキスト入力フィールドでカーソル位置を計算する関数。翻訳対象は通常ユーザー入力なので
	-- フックしても lookup ヒットしないが、念のため整合性のため通す
	if type(DrawStringCursorIndex) == "function" then
		local _DrawStringCursorIndex = DrawStringCursorIndex
		DrawStringCursorIndex = function(size, font, text, curX, curY, ...)
			return _DrawStringCursorIndex(size, font, stripRawMark(lookup(text)), curX, curY, ...)
		end
	end
end

function localization:Init()
	self:LoadLanguage("en")
	self:InstallDrawStringHooks()
end

return localization
