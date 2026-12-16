using UnrealBuildTool;
public class SPForge : ModuleRules
{
    public SPForge(ReadOnlyTargetRules Target):base(Target)
    {
        PCHUsage=PCHUsageMode.UseExplicitOrSharedPCHs;
        bUseUnity=false;
        PrivateIncludePaths.Add(System.IO.Path.Combine(EngineDirectory,"Source","Editor","UMGEditor","Private"));
        PublicDependencyModuleNames.AddRange(new string[] {"Core", "CoreUObject", "Engine"});
        PrivateDependencyModuleNames.AddRange(new string[] {
            "SkeletalMeshEditor","InputCore","UnrealEd","AssetRegistry","AssetTools","BlueprintGraph","Kismet","KismetCompiler",
            "GraphEditor","UMG","UMGEditor","AnimGraph","AnimGraphRuntime",
            "Slate","SlateCore","SlateNullRenderer","ApplicationCore","Projects","Json","JsonUtilities"
        });
    }
}
