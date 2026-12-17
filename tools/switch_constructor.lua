-- Switch Constructor for Aseprite
-- Turns top-level Layer Groups into Switch folders (1 visible layer per group)
-- and exports each part separately as a horizontal sprite sheet PNG.

local spr = app.activeSprite
if not spr then
  app.alert("Open a sprite first.")
  return
end

local function sanitizeName(name)
  return (name:gsub('[\\/:*?"<>|]', "_"))
end

-- Returns top-level groups in reverse order (topmost layer first, matching Timeline)
local function getGroups(sprite)
  local groups = {}
  for i = #sprite.layers, 1, -1 do
    local layer = sprite.layers[i]
    if layer.isGroup then
      table.insert(groups, layer)
    end
  end
  return groups
end

local function getVisibleChildIndex(group)
  for i, child in ipairs(group.layers) do
    if child.isVisible then
      return i
    end
  end
  return #group.layers > 0 and 1 or 0
end

local function activateGroup(group)
  if not group then return end
  if #group.layers > 0 then
    local curIdx = getVisibleChildIndex(group)
    if curIdx > 0 and group.layers[curIdx] then
      app.activeLayer = group.layers[curIdx]
    end
  else
    app.activeLayer = group
  end
  app.refresh()
end

local function isGroupActive(group)
  local active = app.activeLayer
  if not active or not group then return false end
  return active == group or active.parent == group
end

local function setSwitchLayer(group, targetIndex)
  if #group.layers == 0 then
    app.activeLayer = group
    app.refresh()
    return 0
  end
  if targetIndex < 1 then targetIndex = #group.layers end
  if targetIndex > #group.layers then targetIndex = 1 end

  app.transaction("Switch Layer", function()
    group.isVisible = true
    for i, child in ipairs(group.layers) do
      child.isVisible = (i == targetIndex)
    end
  end)
  app.activeLayer = group.layers[targetIndex]
  app.refresh()
  return targetIndex
end

local function snapshotVisibility(layers, map)
  for _, layer in ipairs(layers) do
    map[layer] = layer.isVisible
    if layer.isGroup then
      snapshotVisibility(layer.layers, map)
    end
  end
end

local function restoreVisibility(layers, map)
  for _, layer in ipairs(layers) do
    if map[layer] ~= nil then
      layer.isVisible = map[layer]
    end
    if layer.isGroup then
      restoreVisibility(layer.layers, map)
    end
  end
end

local function hideAll(layers)
  for _, layer in ipairs(layers) do
    layer.isVisible = false
    if layer.isGroup then
      hideAll(layer.layers)
    end
  end
end

local function exportAllParts(sprite)
  if not sprite.filename or sprite.filename == "" or not app.fs.isFile(sprite.filename) then
    app.alert("Save the .aseprite file first so we know where to create the export folder.")
    return
  end

  local groups = getGroups(sprite)
  local nonEmpty = {}
  for _, g in ipairs(groups) do
    if #g.layers > 0 then
      table.insert(nonEmpty, g)
    end
  end

  if #nonEmpty == 0 then
    app.alert("No non-empty Layer Groups found.")
    return
  end

  local baseDir = app.fs.filePath(sprite.filename)
  local exportRoot = app.fs.joinPath(baseDir, "export")
  app.fs.makeDirectory(exportRoot)

  local savedVis = {}
  snapshotVisibility(sprite.layers, savedVis)

  local exported = 0
  for _, group in ipairs(nonEmpty) do
    local groupDir = app.fs.joinPath(exportRoot, sanitizeName(group.name))
    app.fs.makeDirectory(groupDir)

    for _, child in ipairs(group.layers) do
      hideAll(sprite.layers)
      group.isVisible = true
      child.isVisible = true

      local outFile = app.fs.joinPath(groupDir, sanitizeName(child.name) .. ".png")
      app.command.ExportSpriteSheet {
        ui = false,
        askOverwrite = false,
        type = SpriteSheetType.HORIZONTAL,
        textureFilename = outFile
      }
      exported = exported + 1
    end
  end

  restoreVisibility(sprite.layers, savedVis)
  app.refresh()
  app.alert("Exported " .. exported .. " parts to:\n" .. exportRoot)
end

-- Theme & drawing helpers
local function themeColor(name, fallback)
  local ok, col = pcall(function() return app.theme.color[name] end)
  if ok and col then return col end
  return fallback
end

local function drawButtonRect(gc, rect, state)
  local part = "button_normal"
  if state == "pressed" then
    part = "button_selected"
  elseif state == "hot" then
    part = "button_hot"
  end

  local ok = pcall(function()
    gc:drawThemeRect(part, rect)
  end)

  if not ok then
    local bg = themeColor("face", Color{ r = 100, g = 100, b = 100 })
    if state == "pressed" then
      bg = themeColor("selected", Color{ r = 70, g = 110, b = 160 })
    elseif state == "hot" then
      bg = themeColor("hot_face", Color{ r = 125, g = 125, b = 125 })
    end
    gc.color = bg
    gc:fillRect(rect)
    gc.color = Color{ r = 45, g = 45, b = 45 }
    gc:strokeRect(rect)
  end
end

local function drawEye(gc, rect, visible, color)
  gc.color = color
  local cx = rect.x + math.floor(rect.width / 2)
  local cy = rect.y + math.floor(rect.height / 2)
  if visible then
    -- Crisp open pixel-art eye (9x5)
    gc:fillRect(Rectangle(cx - 2, cy - 2, 5, 1))
    gc:fillRect(Rectangle(cx - 4, cy - 1, 2, 1))
    gc:fillRect(Rectangle(cx + 3, cy - 1, 2, 1))
    gc:fillRect(Rectangle(cx - 4, cy,     1, 1))
    gc:fillRect(Rectangle(cx + 4, cy,     1, 1))
    gc:fillRect(Rectangle(cx - 4, cy + 1, 2, 1))
    gc:fillRect(Rectangle(cx + 3, cy + 1, 2, 1))
    gc:fillRect(Rectangle(cx - 2, cy + 2, 5, 1))
    -- Pupil
    gc:fillRect(Rectangle(cx - 1, cy - 1, 3, 3))
  else
    -- Closed eye (flat eyelid line + small downward lash ticks)
    gc:fillRect(Rectangle(cx - 4, cy, 9, 1))
    gc:fillRect(Rectangle(cx - 2, cy + 1, 1, 1))
    gc:fillRect(Rectangle(cx,     cy + 1, 1, 1))
    gc:fillRect(Rectangle(cx + 2, cy + 1, 1, 1))
  end
end

local function drawArrow(gc, rect, dir, color)
  gc.color = color
  local cx = rect.x + math.floor(rect.width / 2)
  local cy = rect.y + math.floor(rect.height / 2) - 2
  if dir == "up" then
    for row = 0, 3 do
      gc:fillRect(Rectangle(cx - row, cy + row, row * 2 + 1, 1))
    end
  else
    for row = 0, 3 do
      local half = 3 - row
      gc:fillRect(Rectangle(cx - half, cy + row, half * 2 + 1, 1))
    end
  end
end

local function truncateText(gc, text, maxWidth)
  if gc:measureText(text).width <= maxWidth then
    return text
  end
  local ellipsis = "..."
  local ellW = gc:measureText(ellipsis).width
  local res = text
  while #res > 1 and gc:measureText(res).width + ellW > maxWidth do
    res = res:sub(1, #res - 1)
  end
  return res .. ellipsis
end

local function pointInRect(x, y, r)
  return x >= r.x and x < r.x + r.width and y >= r.y and y < r.y + r.height
end

-- Dialogs for renaming, layer picking, and folder creation
local dlg = nil
local buildDialog

local function openRenameDialog(title, currentName, onConfirm)
  local rdlg = Dialog(title)
  rdlg:entry{ id = "name", label = "Name:", text = currentName }
  rdlg:button{ id = "ok", text = "OK", focus = true }
  rdlg:button{ id = "cancel", text = "Cancel" }
  rdlg:show()
  if rdlg.data.ok and rdlg.data.name and rdlg.data.name ~= "" then
    onConfirm(rdlg.data.name)
    app.refresh()
    if dlg then dlg:repaint() end
  end
end

local function openLayerPicker(group)
  if #group.layers == 0 then
    activateGroup(group)
    if dlg then dlg:repaint() end
    return
  end
  local curIdx = getVisibleChildIndex(group)
  local pickDlg = Dialog(group.name)
  for i, child in ipairs(group.layers) do
    local prefix = (i == curIdx) and "> " or "  "
    pickDlg:button{
      text = prefix .. child.name,
      onclick = function()
        setSwitchLayer(group, i)
        pickDlg:close()
        if dlg then dlg:repaint() end
      end
    }
    pickDlg:newrow()
  end
  pickDlg:show()
end

local function addNewLayerToGroup(sprite, group)
  local newIdx = 1
  app.transaction("Add Switch Layer", function()
    local newLayer = sprite:newLayer()
    newLayer.parent = group
    newLayer.stackIndex = #group.layers
    newLayer.name = tostring(#group.layers)
    newIdx = #group.layers
  end)
  setSwitchLayer(group, newIdx)
  if dlg then dlg:repaint() end
end

local function addNewFolder(sprite)
  local groups = getGroups(sprite)
  local defaultName = "Folder " .. tostring(#groups + 1)
  openRenameDialog("New Folder", defaultName, function(newName)
    local created = nil
    app.transaction("New Switch Folder", function()
      created = sprite:newGroup()
      created.parent = sprite
      created.stackIndex = #sprite.layers
      created.name = newName
    end)
    if created then
      app.activeLayer = created
    end
    app.refresh()
    buildDialog()
  end)
end

local function moveGroupInPlace(groups, idx, dir)
  -- dir = -1 moves UP in UI (higher stackIndex), dir = +1 moves DOWN in UI (lower stackIndex)
  local targetIdx = idx + dir
  if targetIdx < 1 or targetIdx > #groups then return end

  local group = groups[idx]
  local other = groups[targetIdx]
  local targetStack = other.stackIndex

  app.transaction("Reorder Folder", function()
    group.stackIndex = targetStack
  end)

  -- Swap in our local list so we don't need to close/reopen the dialog
  groups[idx], groups[targetIdx] = groups[targetIdx], groups[idx]
  activateGroup(group)
  if dlg then dlg:repaint() end
end

-- Layout constants for each folder row
local ROW_W = 224
local ROW_H = 44
local BTN_EYE    = Rectangle(0,   0, 20,  18)
local LABEL_RECT = Rectangle(24,  0, 154, 18)
local BTN_UP     = Rectangle(182, 0, 20,  18)
local BTN_DOWN   = Rectangle(204, 0, 20,  18)
local BTN_Y = 20
local BTN_H = 22
local BTN_LEFT  = Rectangle(0,   BTN_Y, 24,  BTN_H)
local BTN_MID   = Rectangle(28,  BTN_Y, 140, BTN_H)
local BTN_RIGHT = Rectangle(172, BTN_Y, 24,  BTN_H)
local BTN_ADD   = Rectangle(200, BTN_Y, 24,  BTN_H)

buildDialog = function()
  local prevBounds = nil
  if dlg then
    prevBounds = dlg.bounds
    dlg:close()
  end

  spr = app.activeSprite
  if not spr then
    app.alert("No active sprite.")
    return
  end

  local groups = getGroups(spr)

  dlg = Dialog("Switch Constructor")

  if #groups == 0 then
    dlg:label{ text = "No folders yet. Click '+ New Folder' below." }
    dlg:newrow()
  end

  for idx = 1, #groups do
    local initGroup = groups[idx]
    if #initGroup.layers > 0 then
      local currentIdx = getVisibleChildIndex(initGroup)
      app.transaction("Init Switch Folder", function()
        for i, child in ipairs(initGroup.layers) do
          child.isVisible = (i == currentIdx)
        end
      end)
    end

    local hoverPart = nil
    local pressedPart = nil

    local function hitTest(x, y)
      if pointInRect(x, y, BTN_EYE)    then return "eye"   end
      if pointInRect(x, y, LABEL_RECT) then return "label" end
      if pointInRect(x, y, BTN_UP)     then return "up"    end
      if pointInRect(x, y, BTN_DOWN)   then return "down"  end
      if pointInRect(x, y, BTN_LEFT)   then return "left"  end
      if pointInRect(x, y, BTN_MID)    then return "mid"   end
      if pointInRect(x, y, BTN_RIGHT)  then return "right" end
      if pointInRect(x, y, BTN_ADD)    then return "add"   end
      return nil
    end

    dlg:canvas{
      id = "grp_canvas_" .. idx,
      width = ROW_W,
      height = ROW_H,
      onpaint = function(ev)
        local group = groups[idx]
        if not group then return end

        local gc = ev.context
        local bgCol = themeColor("window_face", Color{ r = 60, g = 60, b = 60 })
        local textCol = themeColor("text", Color{ r = 230, g = 230, b = 230 })
        local btnTextNormal = themeColor("button_normal_text", textCol)
        local btnTextHot = themeColor("button_hot_text", textCol)
        local activeBg = themeColor("selected", Color{ r = 65, g = 115, b = 185 })
        local activeText = themeColor("selected_text", Color{ r = 255, g = 255, b = 255 })

        local active = isGroupActive(group)
        local visible = group.isVisible

        gc.color = bgCol
        gc:fillRect(Rectangle(0, 0, ROW_W, ROW_H))

        -- Visibility toggle button (eye icon)
        local eyeState = "normal"
        if pressedPart == "eye" then
          eyeState = "pressed"
        elseif hoverPart == "eye" then
          eyeState = "hot"
        end
        drawButtonRect(gc, BTN_EYE, eyeState)
        local eyeCol
        if not visible then
          eyeCol = themeColor("disabled", Color{ r = 120, g = 120, b = 120 })
        else
          eyeCol = (eyeState == "normal") and btnTextNormal or btnTextHot
        end
        drawEye(gc, BTN_EYE, visible, eyeCol)

        -- Folder name label (highlighted when active, dimmed when hidden)
        if active then
          gc.color = activeBg
          gc:fillRect(LABEL_RECT)
          gc.color = activeText
        elseif not visible then
          gc.color = themeColor("disabled", Color{ r = 130, g = 130, b = 130 })
        else
          gc.color = (hoverPart == "label") and btnTextHot or textCol
        end

        local folderText = truncateText(gc, group.name, LABEL_RECT.width - 8)
        local fSize = gc:measureText(folderText)
        local fy = math.floor((LABEL_RECT.height - fSize.height) / 2)
        gc:fillText(folderText, LABEL_RECT.x + 4, fy)

        -- Helper to draw a button with centered text
        local function drawBtn(id, rect, text)
          local state = "normal"
          if pressedPart == id then
            state = "pressed"
          elseif hoverPart == id then
            state = "hot"
          end
          drawButtonRect(gc, rect, state)
          gc.color = (state == "normal") and btnTextNormal or btnTextHot

          local label = truncateText(gc, text, rect.width - 6)
          local tSize = gc:measureText(label)
          local ty = rect.y + math.floor((rect.height - tSize.height) / 2)
          local tx = rect.x + math.floor((rect.width - tSize.width) / 2)
          gc:fillText(label, tx, ty)
        end

        -- Up / Down reorder buttons with crisp pixel arrows
        local function drawArrowBtn(id, rect, dir)
          local state = "normal"
          if pressedPart == id then
            state = "pressed"
          elseif hoverPart == id then
            state = "hot"
          end
          drawButtonRect(gc, rect, state)
          local col = (state == "normal") and btnTextNormal or btnTextHot
          drawArrow(gc, rect, dir, col)
        end

        drawArrowBtn("up",   BTN_UP,   "up")
        drawArrowBtn("down", BTN_DOWN, "down")

        local curIdx = getVisibleChildIndex(group)
        local layerName = (curIdx > 0 and group.layers[curIdx]) and group.layers[curIdx].name or "(empty)"

        drawBtn("left",  BTN_LEFT,  "<")
        drawBtn("mid",   BTN_MID,   layerName)
        drawBtn("right", BTN_RIGHT, ">")
        drawBtn("add",   BTN_ADD,   "+")
      end,
      onmousemove = function(ev)
        local part = hitTest(ev.x, ev.y)
        if part ~= hoverPart then
          hoverPart = part
          dlg:repaint()
        end
      end,
      onmousedown = function(ev)
        local group = groups[idx]
        if not group then return end
        local part = hitTest(ev.x, ev.y)

        if ev.button == MouseButton.RIGHT then
          if part == "label" then
            activateGroup(group)
            dlg:repaint()
            openRenameDialog("Rename Folder", group.name, function(newName)
              app.transaction("Rename Folder", function()
                group.name = newName
              end)
            end)
          elseif part == "mid" then
            local curIdx = getVisibleChildIndex(group)
            if curIdx > 0 and group.layers[curIdx] then
              local child = group.layers[curIdx]
              app.activeLayer = child
              dlg:repaint()
              openRenameDialog("Rename Layer", child.name, function(newName)
                app.transaction("Rename Layer", function()
                  child.name = newName
                end)
              end)
            end
          end
          return
        end

        if ev.button == MouseButton.LEFT then
          pressedPart = part
          dlg:repaint()
        end
      end,
      onmouseup = function(ev)
        if ev.button ~= MouseButton.LEFT then return end
        local group = groups[idx]
        if not group then return end

        local part = hitTest(ev.x, ev.y)
        local clicked = (part ~= nil and part == pressedPart)
        pressedPart = nil
        dlg:repaint()

        if not clicked then return end

        if part == "eye" then
          app.transaction("Toggle Folder Visibility", function()
            group.isVisible = not group.isVisible
          end)
          app.refresh()
          dlg:repaint()
        elseif part == "label" then
          activateGroup(group)
          dlg:repaint()
        elseif part == "up" then
          moveGroupInPlace(groups, idx, -1)
        elseif part == "down" then
          moveGroupInPlace(groups, idx, 1)
        elseif part == "left" then
          local cur = getVisibleChildIndex(group)
          setSwitchLayer(group, cur - 1)
          dlg:repaint()
        elseif part == "right" then
          local cur = getVisibleChildIndex(group)
          setSwitchLayer(group, cur + 1)
          dlg:repaint()
        elseif part == "mid" then
          activateGroup(group)
          dlg:repaint()
          openLayerPicker(group)
        elseif part == "add" then
          addNewLayerToGroup(spr, group)
        end
      end
    }
    dlg:newrow()
  end

  dlg:separator()
  dlg:button{
    text = "+ New Folder",
    onclick = function()
      addNewFolder(spr)
    end
  }
  dlg:newrow()
  dlg:button{
    text = "Random",
    onclick = function()
      for _, group in ipairs(groups) do
        if #group.layers > 0 then
          local rnd = math.random(1, #group.layers)
          setSwitchLayer(group, rnd)
        end
      end
      dlg:repaint()
    end
  }
  dlg:button{
    text = "Refresh",
    onclick = function()
      buildDialog()
    end
  }
  dlg:newrow()
  dlg:button{
    text = "Export All Parts",
    onclick = function()
      exportAllParts(spr)
    end
  }

  dlg:show{ wait = false }
  if prevBounds then
    dlg.bounds = Rectangle(prevBounds.x, prevBounds.y, dlg.bounds.width, dlg.bounds.height)
  end
end

math.randomseed(os.time())
buildDialog()
