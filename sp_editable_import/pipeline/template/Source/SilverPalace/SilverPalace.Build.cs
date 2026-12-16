using UnrealBuildTool;
public class SilverPalace : ModuleRules
{
    public SilverPalace(ReadOnlyTargetRules Target):base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PublicDependencyModuleNames.AddRange(new string[] { "Core","CoreUObject","Engine","InputCore" });
    }
}
