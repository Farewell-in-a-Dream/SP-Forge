using UnrealBuildTool;
public class SilverPalaceEditorTarget : TargetRules
{
    public SilverPalaceEditorTarget(TargetInfo Target) : base(Target)
    {
        Type = TargetType.Editor;
        DefaultBuildSettings = BuildSettingsVersion.V5;
        IncludeOrderVersion = EngineIncludeOrderVersion.Unreal5_4;
        bOverrideBuildEnvironment = true;
        bUseSharedPCHs = false;
        GlobalDefinitions.Add("__has_feature(x)=0");
        ExtraModuleNames.Add("SilverPalace");
    }
}
