# 按钮模板图片规范（templates）

由于不同设备分辨率和游戏画面比例不同，请按平台分别存放你截取的按钮模板：

- `templates/pc/`：Windows PC 端 / 云游戏模板
- `templates/emulator/`：Windows 安卓模拟器模板
- `templates/android/`：安卓真机模板
- `templates/ios/`：iPhone (iOS) 模板

## 推荐截取的模板文件名

| 任务 | 文件名 | 说明 | 是否必需 |
| --- | --- | --- | --- |
| 自动收菜 | `harvest_all.png` | 「一键收获」按钮 | 推荐（有则优先一键） |
| 自动收菜 | `harvest_bubble.png` | 成熟作物头顶的收获气泡/图标 | 逐块收获时必需 |
| 自动收菜 | `popup_confirm.png` | 收获后弹窗的确认按钮 | 可选 |
| 自动收菜 | `popup_close.png` | 收获后弹窗的关闭（×）按钮 | 可选 |
| 自动种菜 | `plant_all.png` | 「一键种植」按钮 | 推荐（有则优先一键） |
| 自动种菜 | `empty_plot.png` | 空地或可种植提示图标 | 逐块种菜时必需 |
| 自动种菜 | `seed_target.png` | 你想种植的目标种子图标（可在配置中改名） | 选种子时必需 |
| 自动种菜 | `plant_confirm.png` | 确认种植按钮 | 可选 |
| 自动浇水 | `water_all.png` | 「一键浇水」按钮 | 推荐（有则优先一键） |
| 自动浇水 | `water_icon.png` | 需要浇水的水滴图标 | 逐块浇水时必需 |

## 快速采集命令

```powershell
python tools/capture_template.py --platform emulator --name harvest_all
```
