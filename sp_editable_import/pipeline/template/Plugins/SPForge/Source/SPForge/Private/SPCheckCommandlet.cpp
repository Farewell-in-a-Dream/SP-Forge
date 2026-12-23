#include "SPCheckCommandlet.h"
#include "TimerManager.h"
#include "SPSettings.h"
#include "Engine/Texture2D.h"
#include "GameFramework/SaveGame.h"
#include "Kismet/GameplayStatics.h"
#include "Misc/PackageName.h"
#include "Engine/SkinnedAssetCommon.h"
#include "UObject/Package.h"
#include "SkeletalMeshEditorSubsystem.h"
#include "AssetCompilingManager.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Widgets/SOverlay.h"
#include "Animation/AnimInstance.h"
#include "Engine/World.h"
#include "Engine/LatentActionManager.h"
#include "UObject/UObjectGlobals.h"
#include "Engine/GameInstance.h"
#include "Engine/LocalPlayer.h"
#include "Engine/SkeletalMesh.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetTree.h"
#include "Animation/AnimBlueprintGeneratedClass.h"
#include "Animation/AnimCurveTypes.h"
#include "Animation/AnimNode_LinkedAnimGraph.h"
#include "Animation/AttributesRuntime.h"
#include "BonePose.h"
#include "Components/Button.h"
#include "Components/CanvasPanel.h"
#include "Components/CheckBox.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Blueprint/WidgetLayoutLibrary.h"
#include "Components/Border.h"
#include "Components/ScrollBox.h"
#include "Components/Slider.h"
#include "Components/TextBlock.h"
#include "Components/WidgetSwitcher.h"
#include "Components/Image.h"
#include "Components/VerticalBox.h"
#include "Components/HorizontalBox.h"
#include "Components/SkeletalMeshComponent.h"
#include "Rendering/SkeletalMeshRenderData.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/Pawn.h"
#include "Animation/SkeletalMeshActor.h"
#include "UObject/UnrealType.h"
#include "Kismet/KismetSystemLibrary.h"
#include "Framework/Application/SlateApplication.h"
#include "Framework/Application/SlateUser.h"
#include "Input/HittestGrid.h"
#include "Layout/WidgetPath.h"
#include "Misc/MemStack.h"
#include "Misc/ScopeExit.h"
#include "Modules/ModuleManager.h"
#include "Interfaces/ISlateNullRendererModule.h"
#include "Widgets/SVirtualWindow.h"
#include "Widgets/SWidget.h"

USPCheckCommandlet::USPCheckCommandlet()
{
    IsEditor=true;IsServer=false;IsClient=false;LogToConsole=true;ShowErrorCount=true;
}
#define SP_REQUIRE(Test,Info) do{ if(!(Test)){UE_LOG(LogTemp,Error,TEXT("SP_VERIFY FAILED: %s"),TEXT(Info));return 1;}else{UE_LOG(LogTemp,Display,TEXT("SP_VERIFY PASS: %s"),TEXT(Info));} }while(false)
#include "BoneControllers/AnimNode_AnimDynamics.h"
namespace {
int CheckDynamics(FSPSettings& Config,bool RequireMotion){
    FEditorScriptExecutionGuard AllowScripts;
    const FString Path=Config.Mesh+TEXT(".")+FPackageName::GetShortName(Config.Mesh);
    auto* Mesh=LoadObject<USkeletalMesh>(nullptr,*Path);
    SP_REQUIRE(Mesh && Mesh->GetSkeleton() && !Config.Dynamics.IsEmpty(),"physics mesh and skeleton loaded");
    const auto* Host=Cast<UAnimBlueprintGeneratedClass>(Mesh->GetPostProcessAnimBlueprint().Get());
    SP_REQUIRE(Host && Host->GetTargetSkeleton()==Mesh->GetSkeleton(),"physics host skeleton");
    SP_REQUIRE(Host->GetLinkedAnimGraphNodeProperties().Num()==(Config.Post.IsEmpty()?0:1),"original post graph retained");
    UWorld::InitializationValues Init;
    Init.AllowAudioPlayback(false).CreatePhysicsScene(true).CreateNavigation(false).CreateAISystem(false)
        .RequiresHitProxies(false).ShouldSimulatePhysics(false).SetTransactional(false);
    UWorld* World=UWorld::CreateWorld(EWorldType::Game,false,NAME_None,nullptr,true,ERHIFeatureLevel::Num,&Init);
    SP_REQUIRE(World,"physics probe world");
    FWorldContext& Context=GEngine->CreateNewWorldContext(EWorldType::Game);
    Context.SetCurrentWorld(World);
    auto* Owner=World->SpawnActor<AActor>();
    auto* Target=NewObject<USkeletalMeshComponent>(Owner);
    Owner->SetRootComponent(Target);
    Target->SetAnimationMode(EAnimationMode::AnimationSingleNode);
    Target->SetSkeletalMeshAsset(Mesh);
    Target->RegisterComponent();
    const int32 Result=[&]()->int32{
        auto* Instance=Target->GetPostProcessInstance();
        SP_REQUIRE(Instance && Instance->GetClass()==Host && Instance->GetLinkedInputPoseNode(),"dynamic post process instantiated");
        const auto& Ref=Mesh->GetRefSkeleton();
        TSet<int32> Added;
        TArray<int32> Heads;
        for(const FSPChain& Chain:Config.Dynamics){
            int32 Parent=Ref.FindBoneIndex(Chain.Parent);
            SP_REQUIRE(Parent!=INDEX_NONE,"anchor found");
            for(FName Name:Chain.Bones){
                const int32 Index=Ref.FindBoneIndex(Name);
                SP_REQUIRE(Index!=INDEX_NONE && Ref.GetParentIndex(Index)==Parent && !Added.Contains(Index),"physics chain hierarchy");
                if(Name==Chain.Bones[0])Heads.Add(Index);
                Added.Add(Index);
                Parent=Index;
            }
        }
        struct FPairProbe { int32 Index, Driver; FVector Joint, Center; double Radius; };
        TArray<FPairProbe> Pairs;
        int32 Num=0;
        for(auto* Field:Host->GetAnimNodeProperties()){
            if(Field->Struct->GetFName()!=TEXT("AnimNode_AnimDynamics"))continue;
            auto* Node=Field->ContainerPtrToValuePtr<FAnimNode_AnimDynamics>(Instance);
            const auto* Record=Config.Dynamics.FindByPredicate([&](const auto& C){return C.Bones.Contains(Node->BoundBone.BoneName);});
            SP_REQUIRE(Record && Node->PhysicsBodyDefinitions.Num()==1 &&
                FMath::IsNearlyEqual(Record->Gravity,Node->GravityScale) &&
                FMath::IsNearlyEqual(Record->Alpha,Node->Alpha),"dynamic node configuration");
            SP_REQUIRE(Node->bOverrideAngularDamping && Node->bOverrideLinearDamping &&
                       Node->AngularDampingOverride==Record->SolverDamping() &&
                       Node->LinearDampingOverride==Record->SolverDamping() &&
                       Node->AngularDampingOverride<1.f,"linear and angular damping match the requested decay");
            SP_REQUIRE(Node->bUseSphericalLimits==!Record->Spheres.IsEmpty() && Node->SphericalLimits.Num()==Record->Spheres.Num(),"collision budget and enabled state");
            const auto& Def=Node->PhysicsBodyDefinitions[0];
            for(int32 J=0;J<Record->Spheres.Num();++J){
                const auto& L=Node->SphericalLimits[J];const auto& S=Record->Spheres[J];
                const int32 Driver=Ref.FindBoneIndex(S.Driver);
                SP_REQUIRE(Driver!=INDEX_NONE && !Added.Contains(Driver) && L.DrivingBone.BoneName==S.Driver &&
                    L.LimitType==ESphericalLimitType::Outer && FMath::IsNearlyEqual(L.LimitRadius,S.Radius) &&
                    L.DrivingBone.IsValidToEvaluate(Instance->GetRequiredBones()),"outer sphere on available original bone");
                FTransform Rest=Ref.GetRefBonePose()[Driver];
                for(int K=Ref.GetParentIndex(Driver);K!=INDEX_NONE;K=Ref.GetParentIndex(K))Rest*=Ref.GetRefBonePose()[K];
                SP_REQUIRE(Rest.TransformPosition(L.SphereLocalOffset).Equals(S.RestCenter,0.002),"collision proxy rest center roundtrip");
                SP_REQUIRE((Record->ContactRadius>0.f)?
                    (Def.CollisionType==AnimPhysCollisionType::CustomSphere && FMath::IsNearlyEqual(Def.SphereCollisionRadius,Record->ContactRadius)):
                    Def.CollisionType==AnimPhysCollisionType::CoM,"no implicit extra thickness");
                Pairs.Add(FPairProbe{Ref.FindBoneIndex(Node->BoundBone.BoneName),Driver,Def.LocalJointOffset,L.SphereLocalOffset,L.LimitRadius+Record->ContactRadius});
            }
            ++Num;
        }
        SP_REQUIRE(Num==Added.Num(),"one solver per active segment");
        USkeletalMeshComponent* Reference=nullptr;
        if(RequireMotion && !Pairs.IsEmpty()){
            auto* Control=World->SpawnActor<AActor>();
            Reference=NewObject<USkeletalMeshComponent>(Control);
            Control->SetRootComponent(Reference);
            Reference->SetAnimationMode(EAnimationMode::AnimationSingleNode);
            Reference->SetSkeletalMeshAsset(Mesh);
            Reference->RegisterComponent();
            auto* NoLimits=Reference->GetPostProcessInstance();
            SP_REQUIRE(NoLimits && NoLimits!=Instance,"isolated no-contact control");
            for(auto* Field:Host->GetAnimNodeProperties()){
                if(Field->Struct->GetFName()!=TEXT("AnimNode_AnimDynamics"))continue;
                auto* Node=Field->ContainerPtrToValuePtr<FAnimNode_AnimDynamics>(NoLimits);
                Node->bUseSphericalLimits=false;
                Node->SphericalLimits.Reset();
            }
        }
        struct FStats {double Sum=0,Max=0;int32 Hits=0;};
        FStats With,Without;
        auto Measure=[&](USkeletalMeshComponent* Component,FStats& Stats){
            const auto& Space=Component->GetComponentSpaceTransforms();
            double Depth=0;
            for(const auto& Pair:Pairs){
                const auto Center=Space[Pair.Driver].TransformPosition(Pair.Center);
                const auto Proxy=Space[Pair.Index].TransformPosition(Pair.Joint);
                if(Center.ContainsNaN() || Proxy.ContainsNaN())return false;
                Depth=FMath::Max(Depth,Pair.Radius-FVector::Dist(Center,Proxy));
            }
            Stats.Max=FMath::Max(Stats.Max,Depth);Stats.Sum+=Depth;
            Stats.Hits+=Depth>0.01;
            return true;
        };
        TMap<int32,double> MaxAngle;
        double AnchorError=0,JointError=0;
        for(int32 Frame=0;Frame<180;++Frame){
            const double Phase=FMath::Min(Frame,144)*UE_PI/12.;
            const float Dt=Frame<60 ? 1.f/60.f : (Frame<120?1.f/30.f:1.f/120.f);
            const FVector Offset(6.*FMath::Sin(Phase),4.*(1.-FMath::Cos(Phase)),0.);
            Target->SetWorldLocation(Offset);
            Target->SetLastRenderTime(World->GetTimeSeconds());
            Target->TickAnimation(Dt,false);Target->RefreshBoneTransforms();
            if(Reference){
                Reference->SetWorldLocation(Offset);Reference->SetLastRenderTime(World->GetTimeSeconds());
                Reference->TickAnimation(Dt,false);Reference->RefreshBoneTransforms();
                if(!Measure(Target,With)||!Measure(Reference,Without))return 1;
            }
            const auto Local=Target->GetBoneSpaceTransformsView();
            if(Local.Num()!=Ref.GetNum())return 1;
            for(const int32 Index:Added){
                if(Local[Index].ContainsNaN() || !Local[Index].GetRotation().IsNormalized())return 1;
                JointError=FMath::Max(JointError,FVector::Dist(Local[Index].GetTranslation(),Ref.GetRefBonePose()[Index].GetTranslation()));
                if(JointError>50.){
                    UE_LOG(LogTemp,Error,TEXT("SP_PHYS unstable frame=%d bone=%s offset_cm=%f"),Frame,*Ref.GetBoneName(Index).ToString(),JointError);
                    return 1;
                }
                double& Peak=MaxAngle.FindOrAdd(Index);
                Peak=FMath::Max(Peak,Local[Index].GetRotation().AngularDistance(Ref.GetRefBonePose()[Index].GetRotation()));
            }
            for(int Index:Heads){
                const int Parent=Ref.GetParentIndex(Index);
                if(!Local[Parent].Equals(Ref.GetRefBonePose()[Parent],0.002))return 1;
                AnchorError=FMath::Max(AnchorError,FVector::Dist(Local[Index].GetTranslation(),Ref.GetRefBonePose()[Index].GetTranslation()));
            }
        }
        for(const auto& Chain:Config.Dynamics){
            double Peak=0;
            for(FName Name:Chain.Bones)Peak=FMath::Max(Peak,MaxAngle.FindRef(Ref.FindBoneIndex(Name)));
            UE_LOG(LogTemp,Display,TEXT("SP_DYNAMICS chain=%s frames=180 angle_deg=%f max_anchor_cm=%f max_joint_cm=%f"),
                *Chain.Bones[0].ToString(),FMath::RadiansToDegrees(Peak),AnchorError,JointError);
            SP_REQUIRE(JointError<0.05 && AnchorError<0.05 && (!RequireMotion || Peak>0.001),"stable physics chain with attached head");
        }
        if(Reference){
            UE_LOG(LogTemp,Display,TEXT("SP_CONTACT frames=180 pairs=%d off_hits=%d on_hits=%d off_peak_cm=%.6f on_peak_cm=%.6f off_sum_cm=%.6f on_sum_cm=%.6f"),Pairs.Num(),Without.Hits,With.Hits,Without.Max,With.Max,Without.Sum,With.Sum);
            Reference->UnregisterComponent();
        }
        if(!Pairs.IsEmpty())UE_LOG(LogTemp,Display,TEXT("SP_CONTACT verified pairs=%d"),Pairs.Num());
        Target->ResetAnimInstanceDynamics(ETeleportType::ResetPhysics);
        Target->TickAnimation(1.f/60.f,false);Target->RefreshBoneTransforms();
        for(int Index:Added)if(Target->GetBoneSpaceTransformsView()[Index].ContainsNaN())return 1;
        UE_LOG(LogTemp,Display,TEXT("SP_DYNAMICS DONE"));
        return 0;
    }();
    Target->UnregisterComponent();
    GEngine->DestroyWorldContext(World);
    World->DestroyWorld(false);
    return Result;
}
int CheckVisibilitySync(FSPSettings& Config,bool TestFive){
    FEditorScriptExecutionGuard AllowScripts;
    const FString Path=Config.Mesh+TEXT(".")+FPackageName::GetShortName(Config.Mesh);
    auto* Mesh=LoadObject<USkeletalMesh>(nullptr,*Path);
    SP_REQUIRE(Mesh && Mesh->GetSkeleton() && Config.Local>=0,"visibility mesh, skeleton and local route load");
    if(TestFive){
        SP_REQUIRE(USkeletalMeshEditorSubsystem::RegenerateLOD(Mesh,Config.LODs,false,false),"transient test LODs");
        FAssetCompilingManager::Get().FinishAllCompilation();
    }
    const FSPRoute& Route=Config.Routes[Config.Local];
    SP_REQUIRE(!Route.VisibilityFollowers.IsEmpty(),"visibility follower plan exists");
    auto* Host=Cast<UAnimBlueprintGeneratedClass>(Mesh->GetPostProcessAnimBlueprint().Get());
    SP_REQUIRE(Host && Host->IsFunctionImplementedInScript(TEXT("BlueprintUpdateAnimation")),"visibility host implements update event");
    SP_REQUIRE(Host->GetLinkedAnimGraphNodeProperties().Num()==(Config.Post.IsEmpty()?0:1),"visibility host retains native post graph");
    UWorld::InitializationValues Init;
    Init.AllowAudioPlayback(false).CreatePhysicsScene(true).CreateNavigation(false).CreateAISystem(false)
        .RequiresHitProxies(false).ShouldSimulatePhysics(false).SetTransactional(false);
    UWorld* World=UWorld::CreateWorld(EWorldType::Game,false,NAME_None,nullptr,true,ERHIFeatureLevel::Num,&Init);
    SP_REQUIRE(World,"visibility probe world");
    FWorldContext& Context=GEngine->CreateNewWorldContext(EWorldType::Game);Context.SetCurrentWorld(World);
    AActor* Owner=World->SpawnActor<AActor>();
    auto* Target=NewObject<USkeletalMeshComponent>(Owner);Owner->SetRootComponent(Target);
    Target->SetAnimationMode(EAnimationMode::AnimationSingleNode);Target->SetSkeletalMeshAsset(Mesh);Target->RegisterComponent();
    const int32 Result=[&]()->int32{
        auto* Anim=Target->GetPostProcessInstance();
        SP_REQUIRE(Anim && Anim->GetClass()==Host,"visibility post process instantiated");
        SP_REQUIRE(!TestFive || Target->GetNumLODs()>=Config.LODs,"TestFive produced all requested LODs");
        auto Update=[&](){Anim->BlueprintUpdateAnimation(1.f/60.f);};
        const int32 Lods=TestFive?Target->GetNumLODs():FMath::Min(Target->GetNumLODs(),Route.LODs);
        SP_REQUIRE(Lods>0,"visibility test LOD0 exists");
        for(const auto& Pair:Route.VisibilityFollowers)SP_REQUIRE(Pair.Key>=0 && Pair.Key<Mesh->GetNumMaterials() && Pair.Value>=0 && Pair.Value<Mesh->GetNumMaterials(),"visibility target and source slots exist");
        for(const auto& Pair:Route.VisibilityFollowers)for(int32 LOD=0;LOD<Lods;++LOD){
            const bool Expected=(LOD%2)==0;
            Target->ShowMaterialSection(Pair.Value,Pair.Value,Expected,LOD);
            Target->ShowMaterialSection(Pair.Key,Pair.Key,!Expected,LOD);
        }
        Update();
        for(const auto& Pair:Route.VisibilityFollowers)for(int32 LOD=0;LOD<Lods;++LOD)SP_REQUIRE(Target->IsMaterialSectionShown(Pair.Key,LOD)==((LOD%2)==0),"each native LOD visibility drives its matching follower section");
        for(const auto& Pair:Route.VisibilityFollowers)for(int32 LOD=0;LOD<Lods;++LOD){
            Target->ShowMaterialSection(Pair.Value,Pair.Value,false,LOD);
            Target->ShowMaterialSection(Pair.Key,Pair.Key,true,LOD);
        }
        Update();
        for(const auto& Pair:Route.VisibilityFollowers)for(int32 LOD=0;LOD<Lods;++LOD)SP_REQUIRE(!Target->IsMaterialSectionShown(Pair.Key,LOD),"native hidden state hides follower section");
        for(const auto& Pair:Route.VisibilityFollowers)for(int32 LOD=0;LOD<Lods;++LOD)Target->ShowMaterialSection(Pair.Value,Pair.Value,true,LOD);
        Update();
        for(const auto& Pair:Route.VisibilityFollowers)for(int32 LOD=0;LOD<Lods;++LOD)SP_REQUIRE(Target->IsMaterialSectionShown(Pair.Key,LOD),"native visible state restores follower section");
        for(const auto& Pair:Route.VisibilityFollowers)for(int32 LOD=0;LOD<Lods;++LOD)Target->ShowMaterialSection(Pair.Key,Pair.Key,false,LOD);
        Update();
        for(const auto& Pair:Route.VisibilityFollowers)for(int32 LOD=0;LOD<Lods;++LOD)SP_REQUIRE(Target->IsMaterialSectionShown(Pair.Key,LOD),"post-process repairs asynchronous section reset without input");
        for(int32 Repeat=0;Repeat<4;++Repeat)Update();
        for(const auto& Pair:Route.VisibilityFollowers)for(int32 LOD=0;LOD<Lods;++LOD)SP_REQUIRE(Target->IsMaterialSectionShown(Pair.Key,LOD),"repeated update is idempotent");
        SP_REQUIRE(Host->GetDefaultObject()!=nullptr,"host default object exists; null component path is guarded before slot reads");
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY visibility-sync pairs=%d lods=%d no-input=1"),Route.VisibilityFollowers.Num(),Lods);
        return 0;
    }();
    Target->UnregisterComponent();
    GEngine->DestroyWorldContext(World);World->DestroyWorld(false);return Result;
}
}

int32 USPCheckCommandlet::Main(const FString& Params)
{
    auto& Config=SPSettings(); if(!Config.Load())return 4;
    const bool HasVisibility=Config.Routes.IsValidIndex(Config.Local) && !Config.Routes[Config.Local].VisibilityFollowers.IsEmpty();
    const bool TeamProbe=HasVisibility && FParse::Param(*Params,TEXT("TeamPreview"));
    if(FParse::Param(*Params,TEXT("VisibilitySync")))return HasVisibility?CheckVisibilitySync(Config,FParse::Param(*Params,TEXT("TestFive"))):5;
    const bool Silent=!Config.HasPanel() && (Config.HasDynamics() || HasVisibility);
    if(FParse::Param(*Params,TEXT("CheckPhysics"))){
        const int32 Result=CheckDynamics(Config,FParse::Param(*Params,TEXT("ProbeMotion")));
        if(Result || !Silent)return Result;
    }else if(!TeamProbe && !Config.HasPanel())return 3;
    USkeletalMesh* Mesh=LoadObject<USkeletalMesh>(nullptr,*(Config.Mesh+TEXT(".")+FPackageName::GetShortName(Config.Mesh)));
    const FString PanelPath=Config.Widget+(Silent?TEXT(".WBP_SPMotion_C"):TEXT(".WBP_Cloak_C"));
    SP_REQUIRE(Mesh,"skeletal mesh loads independently");
    SP_REQUIRE(!FindObject<UClass>(nullptr,*PanelPath),"loading the mesh does not preload the panel");
    auto* Host=Cast<UAnimBlueprintGeneratedClass>(Mesh->GetPostProcessAnimBlueprint().Get());
    const bool Lite=FParse::Param(*Params,TEXT("Lite"));
    const bool PassThrough=Lite || Config.Post.IsEmpty();
    SP_REQUIRE(Host && Host->GetName()==(Lite?TEXT("ABP_CloakLite_C"):TEXT("ABP_CloakHost_C")) && Host->IsFunctionImplementedInScript(TEXT("BlueprintUpdateAnimation")),"mesh -> host + event");
    SP_REQUIRE(Host->GetTargetSkeleton()==Mesh->GetSkeleton(),"host uses the mesh skeleton");
    if(PassThrough){
        SP_REQUIRE(Host->GetLinkedAnimGraphNodeProperties().IsEmpty(),"passthrough only");
    }else{
        SP_REQUIRE(Host->GetLinkedAnimGraphNodeProperties().Num()==1,"one linked animation graph");
        auto* LinkNode=Host->GetLinkedAnimGraphNodeProperties()[0]->ContainerPtrToValuePtr<FAnimNode_LinkedAnimGraph>(Host->GetDefaultObject());
        SP_REQUIRE(LinkNode && LinkNode->InstanceClass && LinkNode->InstanceClass->GetPathName()==(Config.Post+TEXT(".")+FPackageName::GetShortName(Config.Post)+TEXT("_C")) && LinkNode->InputPoses.Num()==1,"original class reference + input pose");
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY linked pose %s"),*LinkNode->InputPoseNames[0].ToString());
    }
    // Exercise five actual component LODs in a transient test. Never save the test reductions.
    const bool TestFive = FParse::Param(*Params,TEXT("TestFive"));
    if(TestFive){
        SP_REQUIRE(USkeletalMeshEditorSubsystem::RegenerateLOD(Mesh,Config.LODs,false,false),"transient test LODs");
        FAssetCompilingManager::Get().FinishAllCompilation();
    }
    UWorld::InitializationValues Init;
    Init.AllowAudioPlayback(false).CreatePhysicsScene(true).CreateNavigation(false).CreateAISystem(false).RequiresHitProxies(false).ShouldSimulatePhysics(false).SetTransactional(false);
    UWorld* W=UWorld::CreateWorld(EWorldType::Game,false,NAME_None,nullptr,true,ERHIFeatureLevel::Num,&Init);
    SP_REQUIRE(W,"test world");
    FWorldContext& Context=GEngine->CreateNewWorldContext(EWorldType::Game);
    Context.SetCurrentWorld(W);
    UGameInstance* Instance=NewObject<UGameInstance>(GEngine);
    Context.OwningGameInstance=Instance;
    W->SetGameInstance(Instance);
    APlayerController* PC=W->SpawnActor<APlayerController>();
    SP_REQUIRE(PC,"local controller");
    ULocalPlayer* Player=NewObject<ULocalPlayer>(GEngine);
    Player->PlayerController=PC;PC->Player=Player;
    W->AddController(PC);
    UE_LOG(LogTemp,Display,TEXT("SP_VERIFY owner local=%d lookup=%d players=%d"),PC->IsLocalPlayerController(),Player->GetPlayerController(W)==PC,W->GetNumPlayerControllers());
    USPProbeInput* SimInput=NewObject<USPProbeInput>(PC);
    PC->PlayerInput=SimInput;
    PC->bShowMouseCursor=false;
    AActor* Owner=W->SpawnActor<APawn>();
    auto* Target=NewObject<USkeletalMeshComponent>(Owner);
    Target->SetSkeletalMeshAsset(Mesh);
    if (!FSlateApplication::IsInitialized()) {
        FSlateApplication::Create();
    }
    if (!FSlateApplication::Get().GetRenderer()) {
        auto Renderer=FModuleManager::LoadModuleChecked<ISlateNullRendererModule>("SlateNullRenderer").CreateSlateNullRenderer();
        FSlateApplication::Get().InitializeRenderer(Renderer);
    }
    FEditorScriptExecutionGuard AllowScripts;
    auto* Viewport=NewObject<UGameViewportClient>(GEngine);
    Context.GameViewport=Viewport;
    Player->ViewportClient=Viewport;
    TSharedRef<SOverlay> Overlay=SNew(SOverlay);
    Viewport->SetViewportOverlayWidget(nullptr,Overlay);
    Target->SetAnimationMode(EAnimationMode::AnimationSingleNode);
    Owner->SetRootComponent(Target);
    if(FParse::Param(*Params,TEXT("FollowTest"))){
#include "CheckFollow.inl"
    }
    Target->RegisterComponent();Target->SetLastRenderTime(W->GetTimeSeconds());
    Owner->SetActorHiddenInGame(false);Target->SetVisibility(true);Target->SetHiddenInGame(false);
    auto* Anim=Target->GetPostProcessInstance();
    SP_REQUIRE(Anim && Anim->GetClass()==Host,"registered mesh instantiated post process");
    auto* ViewProp=FindFProperty<FObjectPropertyBase>(Host,TEXT("SPView"));
    SP_REQUIRE(ViewProp || TeamProbe,"host has valid test interface");
    auto View=[&]()->UUserWidget*{return ViewProp?Cast<UUserWidget>(ViewProp->GetObjectPropertyValue_InContainer(Anim)):nullptr;};
    auto Update=[&](){Target->TickAnimation(1.f/60.f,false);Target->RefreshBoneTransforms();};
    // An isolated commandlet has no frame pump. Drive streaming and latent
    // completion here, never in the generated runtime Blueprints.
    auto PumpWidget=[&](){
        for(int i=0;i<48 && !View();++i){
            Update();
            if(!View()){
                FlushAsyncLoading();
                W->GetLatentActionManager().BeginFrame();
                W->GetLatentActionManager().ProcessLatentActions(nullptr,1.f/60.f);
            }
        }
    };
    auto CleanupWorld=[&](){
        Target->UnregisterComponent();
        Player->ViewportClient=nullptr;
        Context.GameViewport=nullptr;
        PC->Player=nullptr;
        Player->PlayerController=nullptr;
        GEngine->DestroyWorldContext(W);
        W->DestroyWorld(false);
    };
    auto SpawnPreview=[&](AActor* Actor,USkeletalMesh* Asset,bool DisablePost){
        auto* Component=NewObject<USkeletalMeshComponent>(Actor);
        Component->SetDisablePostProcessBlueprint(DisablePost);
        Component->SetSkeletalMeshAsset(Asset);
        Component->SetAnimationMode(EAnimationMode::AnimationSingleNode);
        Actor->SetRootComponent(Component);
        Component->RegisterComponent();
        Component->SetLastRenderTime(W->GetTimeSeconds());
        if(DisablePost)Component->SetComponentTickEnabled(false);
        return Component;
    };
    // Drive the generated widget's Tick, with both real time and delta time advancing.
    // No input or animation code on the disabled preview may wake its post process.
#include "CheckTeamPreview.inl"
    auto CheckPreviewMotion=[&](UUserWidget* Widget,UBorder* Panel)->int32{
        auto* Sim=SpawnPreview(W->SpawnActor<APawn>(),Mesh,false);
        auto* Frozen=SpawnPreview(W->SpawnActor<APawn>(),Mesh,false);
        auto* Follower=SpawnPreview(W->SpawnActor<APawn>(),Mesh,false);
        auto* NoTick=SpawnPreview(W->SpawnActor<APawn>(),Mesh,false);
        auto* NoUpdate=SpawnPreview(W->SpawnActor<APawn>(),Mesh,false);
        Follower->SetLeaderPoseComponent(Target);
        // NullRHI disables OnlyTickPoseWhenRendered components on registration.
        for(auto* M:{Sim,Frozen,Follower,NoTick,NoUpdate}){
            M->GetOwner()->SetActorHiddenInGame(false);
            M->SetHiddenInGame(false);M->SetVisibility(true);
            M->VisibilityBasedAnimTickOption=EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones;
            M->SetComponentTickEnabled(M!=NoTick);
        }
        Sim->VisibilityBasedAnimTickOption=EVisibilityBasedAnimTickOption::AlwaysTickPose;
        Frozen->bPauseAnims=true;
        NoUpdate->bNoSkeletonUpdate=true;
        for(auto* M:{Frozen,Follower,NoTick,NoUpdate})M->SetDisablePostProcessBlueprint(true);
        constexpr float Dt=1.f/60.f;
        auto Advance=[&](){
            W->RealTimeSeconds+=Dt;
            Target->SetLastRenderTime(W->GetTimeSeconds());
            Sim->SetLastRenderTime(W->GetTimeSeconds());
            Widget->Tick(FGeometry(),Dt);
        };
        auto Protected=[&](){
            return Sim->VisibilityBasedAnimTickOption==EVisibilityBasedAnimTickOption::AlwaysTickPose &&
                Frozen->bPauseAnims && Frozen->GetDisablePostProcessBlueprint() &&
                Follower->GetDisablePostProcessBlueprint() && NoUpdate->bNoSkeletonUpdate &&
                NoUpdate->GetDisablePostProcessBlueprint() && NoTick->GetDisablePostProcessBlueprint() &&
                !NoTick->IsComponentTickEnabled();
        };
        SP_REQUIRE(Host->GetPathName()==Config.Host+TEXT(".ABP_CloakHost_C") &&
            Sim->GetPostProcessInstance() && Sim->GetPostProcessInstance()->GetClass()==Host &&
            Sim->IsVisible() && !Sim->GetOwner()->IsHidden() && Sim->IsComponentTickEnabled(),
            "visible ticking preview uses the exact generated host");
        for(int32 Attempt=1;Attempt<=3;++Attempt){
            Sim->SetDisablePostProcessBlueprint(true);
            SP_REQUIRE(Sim->GetDisablePostProcessBlueprint() && !Sim->ShouldEvaluatePostProcessInstance(),
                "same preview starts with disabled post-processing");
            int32 Wait=0;
            while(Wait<132 && Sim->GetDisablePostProcessBlueprint()){
                Advance();++Wait;
            }
            UE_LOG(LogTemp,Display,TEXT("SP_PREVIEW attempt=%d frames=%d disabled=%d tick=%d"),
                Attempt,Wait,Sim->GetDisablePostProcessBlueprint(),Sim->IsComponentTickEnabled());
            SP_REQUIRE(!Sim->GetDisablePostProcessBlueprint() && Sim->ShouldEvaluatePostProcessInstance() &&
                Sim->GetPostProcessInstance() && Sim->GetPostProcessInstance()->GetClass()==Host,
                "automatic post-process recovery on the same component");
            if(Attempt>1)SP_REQUIRE(Wait>1,"a repeated disable does not trigger a reset every frame");
            SP_REQUIRE(Protected(),"paused, follower, no-update and non-ticking previews remain disabled");
        }
        const auto& Ref=Mesh->GetRefSkeleton();
        const int32 Probe=Ref.FindBoneIndex(Config.Dynamics[0].Bones[0]);
        SP_REQUIRE(Probe!=INDEX_NONE,"preview probe uses the authored root");
        double MaxChange=0,MaxOffset=0;
        FQuat Initial=FQuat::Identity;
        for(int K=0;K<60;++K){
            const double Phase=K*UE_PI/12.;
            Sim->SetWorldLocation(FVector(7.*FMath::Sin(Phase),4.*(1.-FMath::Cos(Phase)),0.));
            Advance();
            Sim->TickAnimation(Dt,false);Sim->RefreshBoneTransforms();
            const auto Local=Sim->GetBoneSpaceTransformsView();
            if(!Local.IsValidIndex(Probe)||Local[Probe].ContainsNaN()||!Local[Probe].GetRotation().IsNormalized())return 1;
            if(!K)Initial=Local[Probe].GetRotation();
            MaxChange=FMath::Max(MaxChange,Local[Probe].GetRotation().AngularDistance(Initial));
            MaxOffset=FMath::Max(MaxOffset,FVector::Dist(Local[Probe].GetTranslation(),Ref.GetRefBonePose()[Probe].GetTranslation()));
        }
        UE_LOG(LogTemp,Display,TEXT("SP_PREVIEW frames=60 head_deg=%f max_anchor_cm=%f bone=%s"),
            FMath::RadiansToDegrees(MaxChange),MaxOffset,*Ref.GetBoneName(Probe).ToString());
        if(!Silent || FParse::Param(*Params,TEXT("ProbeMotion")))SP_REQUIRE(MaxChange>0.001 && MaxOffset<0.05,"restored preview actually simulates with attached head");
        SP_REQUIRE(Protected() && Anim==Target->GetPostProcessInstance() && !Target->GetDisablePostProcessBlueprint() &&
            View()==Widget && Widget->IsInViewport() && Overlay->GetChildren()->Num()==1 &&
            !PC->bShowMouseCursor && (!Panel || !Panel->IsVisible()),"live owner and input preserved during preview recovery");
        Follower->SetLeaderPoseComponent(nullptr);
        for(auto* M:{Sim,Frozen,Follower,NoTick,NoUpdate}){
            auto* Actor=M->GetOwner();M->UnregisterComponent();Actor->Destroy();
        }
        W->RealTimeSeconds+=2.1;
        for(int K=0;K<18;++K)Widget->Tick(FGeometry(),Dt);
        return 0;
    };
    if(Silent){
        const int32 Result=[&]()->int32{
            Update();
            SP_REQUIRE(!View(),"motion widget waits for the async class request");
            PumpWidget();
            auto* Widget=View();
            SP_REQUIRE(Widget && Widget->GetClass()->GetPathName()==PanelPath &&
                Widget->IsInViewport() && Widget->GetOwningPlayer()==PC && Overlay->GetChildren()->Num()==1,
                "SPView bootstrapped one WBP_SPMotion without a key");
            auto* Root=Cast<UCanvasPanel>(Widget->GetRootWidget());
            SP_REQUIRE(Root && Root->GetChildrenCount()==0 && Root->GetVisibility()==ESlateVisibility::HitTestInvisible &&
                Widget->GetVisibility()==ESlateVisibility::HitTestInvisible && !Widget->TakeWidget()->SupportsKeyboardFocus(),
                "silent widget has an empty input-transparent canvas and cannot take keyboard focus");
            SP_REQUIRE(!PC->bShowMouseCursor && !PC->IsMoveInputIgnored() && !PC->IsLookInputIgnored(),
                "motion bootstrap leaves gameplay input alone");
            if(Config.HasDynamics() && CheckPreviewMotion(Widget,nullptr))return 1;
            for(bool Down:{true,false}){
                SimInput->SetTestKey(EKeys::F8,Down);
                Update();Widget->Tick(FGeometry(),1.f/60.f);
                SP_REQUIRE(PC->IsInputKeyDown(EKeys::F8)==Down && !PC->bShowMouseCursor &&
                    !PC->IsMoveInputIgnored() && !PC->IsLookInputIgnored() &&
                    View()==Widget && Widget->IsInViewport() && Overlay->GetChildren()->Num()==1 &&
                    Root->GetChildrenCount()==0 && Widget->GetVisibility()==ESlateVisibility::HitTestInvisible,
                    "F8 passes through without opening a panel or changing input");
            }
            return 0;
        }();
        if(auto* Widget=View())Widget->RemoveFromParent();
        CleanupWorld();
        if(!Result)UE_LOG(LogTemp,Display,TEXT("SP_MOTION_SILENT DONE"));
        return Result;
    }
    if(FParse::Param(*Params,TEXT("CheckMorphs")) || (!Config.HasControls() && Config.HasMorphs())){
#include "CheckMorphs.inl"
    }
    const auto& First=Config.LocalFirst();const int32 Part=First.Slots[0];
    const bool HasOutfits=Config.Controls.ContainsByPredicate([](const FSPControl& C){return C.Outfit();});
    const FKey PanelKey(*SPPhysical(Config.PanelKey));
    SP_REQUIRE(Target->GetMaterialIndex(*First.FirstSlot)==Part && Target->GetNumLODs()==(TestFive?Config.LODs:1),"first control slot and component LOD count");
    // This preview already exists when the first widget is opened. It never ticks again.
    auto* StillOwner=W->SpawnActor<APawn>();
    auto* Still=NewObject<USkeletalMeshComponent>(StillOwner);
    Still->SetSkeletalMeshAsset(Mesh);Still->SetAnimationMode(EAnimationMode::AnimationSingleNode);
    if(HasOutfits)Still->SetDisablePostProcessBlueprint(true);
    StillOwner->SetRootComponent(Still);Still->RegisterComponent();
    if(!HasOutfits){Still->TickAnimation(1.f/60.f,false);Still->RefreshBoneTransforms();}
    Still->SetDisablePostProcessBlueprint(true);Still->SetComponentTickEnabled(false);
    UMaterialInstanceDynamic* StillMat=nullptr;
    if(!HasOutfits && !First.Palette()){
        for(int L=0;L<Still->GetNumLODs();++L)Still->ShowMaterialSection(Part,Part,false,L);
        auto* Source=Config.Mirrors.FindByPredicate([&](const auto& P){return P.Key==Part;});
        SP_REQUIRE(Source,"toggle has original material");StillMat=Still->CreateDynamicMaterialInstance(Source->Value);
        SP_REQUIRE(StillMat && !Still->IsMaterialSectionShown(Part,0),"pre-existing preview disabled, custom section masked");
    }
    // The editor stand-in for the native graph forwards its input too. Exercise
    // both paths, including the additional linked graph on body meshes.
    auto CheckBindings=[&]()->int{
        SP_REQUIRE(Anim->GetLinkedInputPoseNode() && Target->ShouldEvaluatePostProcessInstance() && Anim->ParallelCanEvaluate(Mesh),
                   "post process receives the component pose");
        FMemMark Mark(FMemStack::Get());
        const FBoneContainer& Bones=Anim->GetRequiredBones();
        FCompactPose Pose;
        Pose.ResetToRefPose(Bones);
        const FCompactPoseBoneIndex Root(0);
        Pose[Root].AddToTranslation(FVector(7.0,3.0,1.0));
        const FTransform Input=Pose[Root];
        SP_REQUIRE(Pose.GetNumBones()>1,"test pose has a non-root bone");
        const bool HasLocalMorphBones=Config.Morphs.ContainsByPredicate([&](const FSPMorph& M){
            return M.Route==Config.Local && !M.Bones.IsEmpty();
        });
        const FCompactPoseBoneIndex Child((Config.Dynamics.IsEmpty() && !HasLocalMorphBones)?Pose.GetNumBones()/2:1);
        Pose[Child].AddToTranslation(FVector(0.6,-2.0,1.2));
        const FTransform ChildInput=Pose[Child];
        FBlendedHeapCurve Curve;
        Curve.InitFrom(Bones);
        UE::Anim::FHeapAttributeContainer Attributes;
        TArray<FTransform> BoneTransforms;
        FVector RootTranslation=FVector::ZeroVector;
        // The manual pose injection occurs after RefreshBoneTransforms cleared
        // the proxy's skeleton/component pointers. Re-enter the UE evaluation scope.
        Anim->PreEvaluateAnimation();
        Target->EvaluatePostProcessMeshInstance(BoneTransforms,Pose,Curve,Mesh,RootTranslation,Attributes);
        Anim->PostEvaluateAnimation();
        SP_REQUIRE(Pose[Root].Equals(Input) && Pose[Child].Equals(ChildInput),"non-reference root and child transforms survive post process");
        const auto& Route=Config.Routes[Config.Local];
        for(int32 Index=0;Index<Route.Materials.Num();++Index){
            auto* Material=Target->GetMaterial(Index);
            SP_REQUIRE(Material && Material->GetOutermost()->GetName()==Route.Materials[Index],"expected material on each original and custom slot before UI input");
        }
        return 0;
    };
    // Validate the actor before allowing the async widget load to finish.
    Update();
    SP_REQUIRE(!View(),"animation and materials can run while the UI request is outstanding");
    if(CheckBindings())return 1;
    for(const auto& Rule:Config.Routes[Config.Local].Visibility){
        const bool DefaultShown=!Rule.Value.ContainsByPredicate([](const auto& T){return T.Value>0;});
        SP_REQUIRE(Target->IsMaterialSectionShown(Rule.Key,0)==DefaultShown,"default section selection before first panel tick");
    }
    PumpWidget();
    UClass* PanelClass=FindObject<UClass>(nullptr,*PanelPath);
    SP_REQUIRE(PanelClass && View() && View()->GetClass()==PanelClass,"soft panel request completed and mounted the expected widget");
    {
        SP_REQUIRE(View() && !PC->bShowMouseCursor,"silent controller starts without cursor on recent body");
        SP_REQUIRE(!PC->IsInputKeyDown(PanelKey),"no F8 input required at startup");
    }
    auto* UI=View();
    SP_REQUIRE(UI && UI->IsInViewport() && Overlay->GetChildren()->Num()==1,"animation mounted one widget in viewport");
    SP_REQUIRE(UI->GetOwningPlayer()==PC,"widget owning player");
    auto* TargetProp=FindFProperty<FObjectPropertyBase>(PanelClass,TEXT("TargetMesh"));
    SP_REQUIRE(TargetProp && TargetProp->GetObjectPropertyValue_InContainer(UI)==Target,"host passed mesh");
    Update();Update();
    SP_REQUIRE(View()==UI && Overlay->GetChildren()->Num()==1,"no duplicate on refresh");
    if(CheckBindings())return 1;
    TSharedPtr<SWidget> TestWidget=UI->TakeWidget();
    SP_REQUIRE(TestWidget.IsValid(),"Slate instance");
    UButton* Toggle=Cast<UButton>(UI->GetWidgetFromName(First.Button));
    UButton* Close=Cast<UButton>(UI->GetWidgetFromName(TEXT("ClosePanel")));
    UBorder* Border=Cast<UBorder>(UI->GetWidgetFromName(TEXT("CloakPanel")));
    UTextBlock* State=Cast<UTextBlock>(UI->GetWidgetFromName(First.Status));
    SP_REQUIRE(Toggle && Close && Border && State,"controls");
    SP_REQUIRE(Toggle->OnClicked.IsBound() && Close->OnClicked.IsBound(),"clicks bound");
    auto* Art=Cast<UImage>(UI->GetWidgetFromName(TEXT("SPPanelBackground")));
    SP_REQUIRE(Config.Background.IsEmpty()?!Art:(Art && !Art->GetBrush().GetResourceObject() && !Art->IsVisible()),"art is optional and unloaded before F8");
    auto* Deck=Cast<UWidgetSwitcher>(UI->GetWidgetFromName(TEXT("SPPages")));
    const int32 Pages=Config.Pages();
    SP_REQUIRE(Pages==1?(!Deck && !UI->GetWidgetFromName(Config.PageKey(false,0))):
        (Deck && Deck->GetNumWidgets()==Pages && Deck->GetActiveWidgetIndex()==0),"one page per ten controls, no single-page navigation");
    for(int32 P=0;P<Pages;++P){
        auto* Grid=Cast<UVerticalBox>(UI->GetWidgetFromName(FName(*FString::Printf(TEXT("SPList_%d"),P))));
        const int32 Start=P*FSPSettings::PerPage;
        const int32 Num=FMath::Min(FSPSettings::PerPage,Config.Controls.Num()-Start);
        SP_REQUIRE(Grid && Grid->GetChildrenCount()==(Num+1)/2,"grid row count matches actual controls");
        for(int32 J=0;J<Num;++J){
            auto* Btn=Cast<UButton>(UI->GetWidgetFromName(Config.Controls[Start+J].Button));
            SP_REQUIRE(Btn && Btn->GetParent() && Btn->GetParent()->GetParent()==Grid->GetChildAt(J/2) &&
                Btn->GetStyle().Normal.TintColor.GetSpecifiedColor().A==0.f && Btn->OnClicked.IsBound(),"transparent button in correct row with click handler");
        }
    }
    bool TestedArt=!Art;
    bool TestedPaging=!Deck;
    auto SetMods=[&](const FString& Key,bool Down){
        SimInput->SetTestKey(EKeys::LeftAlt,Down && SPHasMod(Key,TEXT("Alt")));
        SimInput->SetTestKey(EKeys::LeftControl,Down && SPHasMod(Key,TEXT("Ctrl")));
        SimInput->SetTestKey(EKeys::LeftShift,Down && SPHasMod(Key,TEXT("Shift")));
    };
    auto KeyInput=[&](const FString& Key,bool Down){SetMods(Key,Down);SimInput->SetTestKey(FKey(*SPPhysical(Key)),Down);};
    auto Step=[&](bool F7,bool F8){
        KeyInput(First.Key,false);KeyInput(Config.PanelKey,false);
        if(F7)KeyInput(First.Key,true);if(F8)KeyInput(Config.PanelKey,true);
        UI->Tick(FGeometry(),1.f/60.f);
        if(Border->IsVisible() && Art && !TestedArt){
            for(int32 Pass=0;Pass<16 && !Art->GetBrush().GetResourceObject();++Pass){
                FlushAsyncLoading();
                W->GetLatentActionManager().BeginFrame();
                W->GetLatentActionManager().ProcessLatentActions(nullptr,1.f/60.f);
            }
            auto* Texture=Cast<UTexture2D>(Art->GetBrush().GetResourceObject());
            UI->ForceLayoutPrepass();
            TestedArt=Texture && Texture->GetPathName()==Config.Background &&
                Art->GetVisibility()==ESlateVisibility::HitTestInvisible &&
                FMath::IsNearlyEqual(Art->GetColorAndOpacity().A,Config.ImageOpacity) &&
                Border->GetDesiredSize().X<500 && Border->GetDesiredSize().Y<600;
            UE_LOG(LogTemp,Display,TEXT("SP_ART loaded=%d, size=%s, source=%s"),TestedArt,*Border->GetDesiredSize().ToString(),*GetPathNameSafe(Texture));
        }
        if(Border->IsVisible() && Deck && !TestedPaging){
            TestedPaging=true;
            for(bool Forward:{true,false})for(int32 J=0;J<Pages;++J){
                const int32 Page=Deck->GetActiveWidgetIndex();
                auto* Btn=Cast<UButton>(UI->GetWidgetFromName(Config.PageKey(Forward,Page)));
                if(!Btn || !Btn->OnClicked.IsBound()){TestedPaging=false;break;}
                Btn->OnClicked.Broadcast();
                if(Deck->GetActiveWidgetIndex()!=(Page+(Forward?1:Pages-1))%Pages){TestedPaging=false;break;}
            }
            TestedPaging=TestedPaging && Deck->GetActiveWidgetIndex()==0;
        }
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY F7=%d F8=%d UI=%d cursor=%d section9=%d label=%s"),F7,F8,Border->IsVisible(),PC->bShowMouseCursor,Target->IsMaterialSectionShown(Part,0),*State->GetText().ToString());
    };


    const bool Cold=FParse::Param(*Params,TEXT("ReadBack"));
    auto* DiskError=FindFProperty<FBoolProperty>(PanelClass,TEXT("bSPWriteError"));
    auto TickPanel=[&](){UI->Tick(FGeometry(),1.f/60.f);};
    auto Finish=[&](){
        SP_REQUIRE(TestedPaging,"page navigation forward and back, including wraparound");
        SP_REQUIRE(TestedArt,"optional background resolves on first open without intercepting input or resizing the panel");
        TestWidget.Reset();
        CleanupWorld();
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY DONE"));
        return 0;
    };
    if(!Config.Dynamics.IsEmpty() && !Cold && FParse::Param(*Params,TEXT("CheckPreviewMotion")) && !Params.Contains(TEXT("PassiveMesh="))){
        if(CheckPreviewMotion(UI,Border))return 1;
    }
    if(!Cold && !Config.Controls.IsEmpty() && Config.Morphs.IsEmpty() && Config.Dynamics.IsEmpty() && !Params.Contains(TEXT("PassiveMesh="))){
        auto* SwitchPeerOwner=W->SpawnActor<APawn>();
        auto* SwitchPeer=NewObject<USkeletalMeshComponent>(SwitchPeerOwner);
        SwitchPeer->SetSkeletalMeshAsset(Mesh);
        SwitchPeer->SetAnimationMode(EAnimationMode::AnimationSingleNode);
        SwitchPeerOwner->SetRootComponent(SwitchPeer);SwitchPeer->RegisterComponent();
        SwitchPeerOwner->SetActorHiddenInGame(false);SwitchPeer->SetHiddenInGame(false);SwitchPeer->SetVisibility(true);
        SwitchPeer->SetComponentTickEnabled(true);SwitchPeer->SetLastRenderTime(W->GetTimeSeconds());
        SwitchPeer->SetDisablePostProcessBlueprint(true);

        auto* SwitchProtOwner=W->SpawnActor<APawn>();
        auto* SwitchProt=NewObject<USkeletalMeshComponent>(SwitchProtOwner);
        SwitchProt->SetSkeletalMeshAsset(Mesh);
        SwitchProt->SetAnimationMode(EAnimationMode::AnimationSingleNode);
        SwitchProt->bPauseAnims=true;
        SwitchProtOwner->SetRootComponent(SwitchProt);SwitchProt->RegisterComponent();
        SwitchProtOwner->SetActorHiddenInGame(false);SwitchProt->SetHiddenInGame(false);SwitchProt->SetVisibility(true);
        SwitchProt->SetComponentTickEnabled(true);SwitchProt->SetLastRenderTime(W->GetTimeSeconds());
        SwitchProt->SetDisablePostProcessBlueprint(true);

        SP_REQUIRE(SwitchPeer->GetDisablePostProcessBlueprint() && SwitchProt->GetDisablePostProcessBlueprint(),
            "pure-switch APawn peers start with post-process disabled");
        for(int32 I=0;I<60 && SwitchPeer->GetDisablePostProcessBlueprint();++I){
            W->RealTimeSeconds+=1.f/60.f;
            Target->SetLastRenderTime(W->GetTimeSeconds());
            SwitchPeer->SetLastRenderTime(W->GetTimeSeconds());
            TickPanel();
        }
        SP_REQUIRE(!SwitchPeer->GetDisablePostProcessBlueprint() && SwitchPeer->GetPostProcessInstance() &&
            SwitchPeer->GetPostProcessInstance()->GetClass()==Host,
            "pure-switch post-spawn disabled APawn peer recovers post-process");
        SP_REQUIRE(SwitchProt->GetDisablePostProcessBlueprint() && SwitchProt->bPauseAnims,
            "pure-switch paused protected peer remains disabled");
        SwitchPeer->UnregisterComponent();SwitchPeerOwner->Destroy();
        SwitchProt->UnregisterComponent();SwitchProtOwner->Destroy();
        W->RealTimeSeconds+=1.0;
        for(int32 I=0;I<12;++I)TickPanel();
    }
    int32 PaletteRoute=Config.Local;
    auto* PaletteTarget=Target;
    auto* PaletteStill=Still;
    FString OtherPath;
    if(FParse::Value(*Params,TEXT("PassiveMesh="),OtherPath)){
        PaletteRoute=Config.Routes.IndexOfByPredicate([&](const auto& R){return R.Peers.Contains(OtherPath);});
        SP_REQUIRE(Config.Routes.IsValidIndex(PaletteRoute) && Config.Routes[PaletteRoute].HostClass.IsEmpty(),"passive route belongs to the panel");
        auto* Hair=LoadObject<USkeletalMesh>(nullptr,*(OtherPath+TEXT(".")+FPackageName::GetShortName(OtherPath)));
        SP_REQUIRE(Hair && Hair!=Mesh && !Hair->GetPostProcessAnimBlueprint().Get(),"passive mesh keeps its native empty post process");
        PaletteTarget=NewObject<USkeletalMeshComponent>(Owner);
        PaletteTarget->SetupAttachment(Target);
        PaletteTarget->SetSkeletalMeshAsset(Hair);
        PaletteTarget->RegisterComponent();
        PaletteTarget->SetLastRenderTime(W->GetTimeSeconds());
        auto* ProxyOwner=W->SpawnActor<AActor>();
        PaletteStill=SpawnPreview(ProxyOwner,Hair,true);
        PaletteStill->SetLastRenderTime(-100.f);
        SP_REQUIRE(!PaletteTarget->GetPostProcessInstance() && !PaletteStill->GetPostProcessInstance(),"both palette components have no host");
        W->RealTimeSeconds+=2.1;
        for(int I=0;I<48;++I){
            W->RealTimeSeconds+=1./60.;
            TickPanel();
        }
        SP_REQUIRE(View()==UI && !Border->IsVisible() && !PC->bShowMouseCursor &&
            Overlay->GetChildren()->Num()==1 && TargetProp->GetObjectPropertyValue_InContainer(UI)==Target,
            "only the body owns the collapsed widget and cursor before any input");
        TArray<bool> BodyState;
        for(int I=0;I<Target->GetNumMaterials();++I)BodyState.Add(Target->IsMaterialSectionShown(I,0));
        #include "CheckPalette.inl"
        for(int I=0;I<BodyState.Num();++I)SP_REQUIRE(Target->IsMaterialSectionShown(I,0)==BodyState[I],"hair color leaves body mask intact");
        Step(false,true);Step(false,false);
        SP_REQUIRE(Border->IsVisible() && Overlay->GetChildren()->Num()==1,"one body panel opens with passive palette");
        Close->OnClicked.Broadcast();TickPanel();
        Target->SetVisibility(false);Still->SetVisibility(false);
        PaletteTarget->SetLastRenderTime(W->GetTimeSeconds());
        for(int I=0;I<4;++I)TickPanel();
        SP_REQUIRE(!TargetProp->GetObjectPropertyValue_InContainer(UI) && !Border->IsVisible() && !PC->bShowMouseCursor,
                   "a passive mesh cannot take over input when the body disappears");
        for(int I=0;I<420;++I)W->SpawnActor<AActor>();
        KeyInput(Config.PanelKey,true);
        for(int K=0;K<36;++K){
            TickPanel();
            if(Border->IsVisible() || PC->bShowMouseCursor || TargetProp->GetObjectPropertyValue_InContainer(UI))return 1;
        }
        SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor,"pressing F8 while only hair remains never opens the panel");
        Target->SetVisibility(true);
        Target->SetLastRenderTime(W->GetTimeSeconds());
        for(int K=0;K<36;++K)TickPanel();
        SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor && TargetProp->GetObjectPropertyValue_InContainer(UI)==Target,
                   "holding absent F8 through body return cannot reopen the panel");
        KeyInput(Config.PanelKey,false);TickPanel();
        KeyInput(Config.PanelKey,true);TickPanel();KeyInput(Config.PanelKey,false);TickPanel();
        SP_REQUIRE(Border->IsVisible() && PC->bShowMouseCursor,"fresh F8 opens normally on the returned body");
        Target->SetVisibility(false);TickPanel();
        SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor,"body departure closes an open panel immediately");
        PaletteStill->UnregisterComponent();ProxyOwner->Destroy();PaletteTarget->UnregisterComponent();
        UI->RemoveFromParent();Still->UnregisterComponent();StillOwner->Destroy();
        return Finish();
    }
    if(HasOutfits){
        #include "CheckOutfits.inl"
        #include "CheckPalette.inl"
        UI->RemoveFromParent();Still->UnregisterComponent();StillOwner->Destroy();
        return Finish();
    }
    Step(false,false);Update();
    SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor,"before any key F8 panel stays collapsed");
    SP_REQUIRE(DiskError && !DiskError->GetPropertyValue_InContainer(UI),"settings initialized without errors");
    if(!First.Palette()){
        auto* Intent=FindFProperty<FBoolProperty>(PanelClass,First.Hidden);
        SP_REQUIRE(Intent,"saved visibility intent");
        const bool Shown=!Intent->GetPropertyValue_InContainer(UI);
        auto* LateOwner=W->SpawnActor<APawn>();
        auto* Late=SpawnPreview(LateOwner,Mesh,true);
        for(int L=0;L<Late->GetNumLODs();++L)for(int Slot:First.Slots){
            Late->ShowMaterialSection(Slot,Slot,!Shown,L);
        }
        Late->ShowMaterialSection(0,0,false,0);
        for(int I=0;I<22;++I)TickPanel();
        for(int L=0;L<Late->GetNumLODs();++L)for(int Slot:First.Slots){
            SP_REQUIRE(Late->IsMaterialSectionShown(Slot,L)==Shown,"late non-ticking preview receives saved visibility while closed");
        }
        SP_REQUIRE(!Late->IsMaterialSectionShown(0,0) && !Border->IsVisible() && !PC->bShowMouseCursor,
                   "closed synchronization preserves native masks and cursor");
        Late->UnregisterComponent();LateOwner->Destroy();
        if(Config.Routes.Num()==1){
            auto* StandaloneOwner=W->SpawnActor<AActor>();
            auto* Standalone=SpawnPreview(StandaloneOwner,Mesh,true);
            for(int Slot:First.Slots)Standalone->ShowMaterialSection(Slot,Slot,!Shown,0);
            auto* NextScan=FindFProperty<FDoubleProperty>(PanelClass,TEXT("SPNextPartScan"));
            SP_REQUIRE(NextScan,"single part preview has a rate-limited scan");
            NextScan->SetPropertyValue_InContainer(UI,0.0);TickPanel();
            for(int Slot:First.Slots)SP_REQUIRE(Standalone->IsMaterialSectionShown(Slot,0)==Shown,
                "standalone detached preview without animation restored while closed");
            Standalone->UnregisterComponent();StandaloneOwner->Destroy();
        }
    }

    // Load an already-built sibling in this same world. Exercise its real host
    // and UI with two independent components, even if they share slot indices.
    if(Config.Local>0 && !Cold && !Config.ReuseHost){
        const auto& R=Config.Routes[0];const auto& Foreign=Config.FirstBinding(R);
        const auto& Path=R.Peers[0];
        auto* OtherMesh=LoadObject<USkeletalMesh>(nullptr,*(Path+TEXT(".")+FPackageName::GetShortName(Path)));
        SP_REQUIRE(OtherMesh && OtherMesh!=Mesh,"loaded other part family");
        auto* Actor=W->SpawnActor<AActor>();
        auto* Sibling=SpawnPreview(Actor,OtherMesh,false);
        auto TickSibling=[&](){Sibling->TickAnimation(1.f/60.f,false);Sibling->RefreshBoneTransforms();};
        auto* SiblingAnim=Sibling->GetPostProcessInstance();SP_REQUIRE(SiblingAnim,"independent part host");
        auto* SiblingHost=Cast<UAnimBlueprintGeneratedClass>(SiblingAnim->GetClass());
        SP_REQUIRE(SiblingHost && SiblingHost!=Host && SiblingHost->GetTargetSkeleton()==OtherMesh->GetSkeleton() &&
                   SiblingAnim->GetLinkedInputPoseNode(),"each route uses its own pose host");
        auto* ViewField=FindFProperty<FObjectPropertyBase>(SiblingAnim->GetClass(),TEXT("SPView"));
        SP_REQUIRE(ViewField,"other family has widget field");
        for(int K=0;K<48&&!ViewField->GetObjectPropertyValue_InContainer(SiblingAnim);++K)TickSibling();
        SP_REQUIRE(ViewField->GetObjectPropertyValue_InContainer(SiblingAnim)==UI && Overlay->GetChildren()->Num()==1,"both part hosts share one panel");
        TickPanel(); // consume the deferred mesh report
        auto* ExtraList=FindFProperty<FArrayProperty>(PanelClass,TEXT("SPPartTargets"));
        SP_REQUIRE(ExtraList,"panel tracks associations from other part hosts");
        FScriptArrayHelper Registered(ExtraList,ExtraList->ContainerPtrToValuePtr<void>(UI));
        auto* Element=CastField<FObjectPropertyBase>(ExtraList->Inner);
        SP_REQUIRE(Element,"registered peer array stores component references");
        bool Reported=false;
        for(int I=0;I<Registered.Num();++I){
            Reported|=Element->GetObjectPropertyValue(Registered.GetRawPtr(I))==Sibling;
        }
        SP_REQUIRE(Reported && TargetProp->GetObjectPropertyValue_InContainer(UI)==Target,
                   "ordinary actor host reports its mesh without changing panel owner");
        if(!Foreign.Palette()){
            auto* Button=CastChecked<UButton>(UI->GetWidgetFromName(Foreign.Button));
            auto* Intent=FindFProperty<FBoolProperty>(PanelClass,Foreign.Hidden);SP_REQUIRE(Intent,"other part visibility intent");
            const bool Was=Intent->GetPropertyValue_InContainer(UI);const bool LocalVisible=Target->IsMaterialSectionShown(Part,0);
            const bool SharedRoute=Config.Routes[Config.Local].HasSharedControls();
            Button->OnClicked.Broadcast();Step(false,false);
            SP_REQUIRE(Sibling->IsMaterialSectionShown(Foreign.Slots[0],0)==Was &&
                Target->IsMaterialSectionShown(Part,0)==(SharedRoute?Was:LocalVisible),
                "other part button matches route ownership");
            Button->OnClicked.Broadcast();Step(false,false);
            SP_REQUIRE(Sibling->IsMaterialSectionShown(Foreign.Slots[0],0)!=Was,"restored other part independently");
        }
        Sibling->UnregisterComponent();Actor->Destroy();

        const auto* Color=Config.Bindings.FindByPredicate([](const FSPControl& C){return C.Route==0 && C.Palette();});
        auto* Visibility=Foreign.Palette()?nullptr:FindFProperty<FBoolProperty>(PanelClass,Foreign.Hidden);
        const bool WasHidden=Visibility && Visibility->GetPropertyValue_InContainer(UI);
        auto Click=[&](const FSPControl& C){
            CastChecked<UButton>(UI->GetWidgetFromName(C.Button))->OnClicked.Broadcast();
            TickPanel();
        };
        if(Visibility && !WasHidden)Click(Foreign);
        auto* Choice=Color?FindFProperty<FIntProperty>(PanelClass,Color->Hidden):nullptr;
        SP_REQUIRE(!Color || Choice,"foreign palette intent");
        const int OriginalChoice=Choice?Choice->GetPropertyValue_InContainer(UI):0;
        if(Choice && OriginalChoice==0)Click(*Color);
        const int Selected=Choice?Choice->GetPropertyValue_InContainer(UI):0;
        SP_REQUIRE(!Choice || Selected>0,"selected color while panel stays closed");
        auto MatchesPreview=[&](USkeletalMeshComponent* Component){
            if(Visibility){
                for(int L=0;L<Component->GetNumLODs();++L)for(int Slot:Foreign.Slots){
                    if(Component->IsMaterialSectionShown(Slot,L))return false;
                }
            }
            if(Color){
                for(int Slot:Color->Slots){
                    auto* MID=Cast<UMaterialInstanceDynamic>(Component->GetMaterial(Slot));
                    if(!MID)return false;
                    for(const auto& Parameter:Color->Parameters){
                        auto* Texture=MID->K2_GetTextureParameterValue(*Parameter);
                        if(!Texture || Texture->GetOutermost()->GetName()!=Color->Images[Selected])return false;
                    }
                }
            }
            return true;
        };
        auto* AttachedOwner=W->SpawnActor<AActor>();
        auto* Attached=SpawnPreview(AttachedOwner,OtherMesh,true);
        SP_REQUIRE(Attached->AttachToComponent(Target,FAttachmentTransformRules::KeepRelativeTransform),
                   "attached preview uses a separate ordinary actor");
        auto* Deadline=FindFProperty<FDoubleProperty>(PanelClass,TEXT("SPNextPartScan"));
        SP_REQUIRE(Deadline && Deadline->GetPropertyValue_InContainer(UI)>0.0,"ordinary actor scan is rate limited");
        for(int I=0;I<47;++I)TickPanel();
        SP_REQUIRE(MatchesPreview(Attached),"attachment discovery applies route state before a world scan");
        Attached->UnregisterComponent();AttachedOwner->Destroy();

        auto* DetachedOwner=W->SpawnActor<AActor>();
        auto* Detached=SpawnPreview(DetachedOwner,OtherMesh,true);
        SP_REQUIRE(!MatchesPreview(Detached),"detached non-ticking preview joins after initial restore");
        TArray<AActor*> Fillers;
        for(int I=0;I<400;++I)Fillers.Add(W->SpawnActor<AActor>());
        Deadline->SetPropertyValue_InContainer(UI,0.0);
        auto* ScanList=FindFProperty<FArrayProperty>(PanelClass,TEXT("SPPartActors"));
        SP_REQUIRE(ScanList,"detached part scan has independent scratch storage");
        FScriptArrayHelper Pending(ScanList,ScanList->ContainerPtrToValuePtr<void>(UI));
        TickPanel();
        SP_REQUIRE(Pending.Num()>0 && UI->IsInViewport(),"detached part scan is bounded and leaves the panel actor intact");
        for(int I=0;I<4 && Pending.Num()>0;++I)TickPanel();
        SP_REQUIRE(Pending.Num()==0 && MatchesPreview(Detached),"multiple batches find a detached part with its animation disabled");
        SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor && TargetProp->GetObjectPropertyValue_InContainer(UI)==Target,
                   "detached toggle and palette synchronize without opening or reparenting the panel");
        if(Visibility && !WasHidden)Click(Foreign);
        if(Choice)for(int I=0;I<Color->Images.Num() && Choice->GetPropertyValue_InContainer(UI)!=OriginalChoice;++I)Click(*Color);
        Detached->UnregisterComponent();DetachedOwner->Destroy();
        for(auto* Filler:Fillers)Filler->Destroy();
        if(Config.Morphs.ContainsByPredicate([](const FSPMorph& M){return M.Route==0 && !M.Bones.IsEmpty();})){
            auto* RouteOwner=W->SpawnActor<AActor>();
            auto* RoutePeer=NewObject<USkeletalMeshComponent>(RouteOwner);
            RoutePeer->SetDisablePostProcessBlueprint(true);
            RoutePeer->SetSkeletalMeshAsset(OtherMesh);
            RoutePeer->SetAnimationMode(EAnimationMode::AnimationSingleNode);
            RoutePeer->VisibilityBasedAnimTickOption=EVisibilityBasedAnimTickOption::OnlyTickMontagesAndRefreshBonesWhenPlayingMontages;
            RouteOwner->SetRootComponent(RoutePeer);RoutePeer->RegisterComponent();
            RouteOwner->SetActorHiddenInGame(false);RoutePeer->SetHiddenInGame(false);RoutePeer->SetVisibility(true);
            RoutePeer->SetComponentTickEnabled(true);RoutePeer->SetLastRenderTime(W->GetTimeSeconds());
            SP_REQUIRE(RoutePeer->GetDisablePostProcessBlueprint(),
                "secondary route pre-disabled AActor starts with post-process disabled");
            Deadline->SetPropertyValue_InContainer(UI,0.0);
            for(int I=0;I<60 && RoutePeer->GetDisablePostProcessBlueprint();++I){
                W->RealTimeSeconds+=1.f/60.f;
                Target->SetLastRenderTime(W->GetTimeSeconds());
                RoutePeer->SetLastRenderTime(W->GetTimeSeconds());
                TickPanel();
                RoutePeer->TickAnimation(1.f/60.f,false);RoutePeer->RefreshBoneTransforms();
            }
            SP_REQUIRE(!RoutePeer->GetDisablePostProcessBlueprint() && RoutePeer->GetPostProcessInstance() &&
                RoutePeer->GetPostProcessInstance()->GetClass()==SiblingHost &&
                RoutePeer->VisibilityBasedAnimTickOption==EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones,
                "secondary route null-PP AActor recovers post-process and tick option");
            RoutePeer->UnregisterComponent();RouteOwner->Destroy();
        }
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY ROUTES DONE"));
    }
    #include "CheckPalette.inl"
    if(First.Palette()){
        Step(false,true);Step(false,false);
        SP_REQUIRE(Border->IsVisible() && PC->bShowMouseCursor,"texture-only panel opens");
        Close->OnClicked.Broadcast();Step(false,false);
        SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor,"texture-only panel closes");
        if(Cold){UE_LOG(LogTemp,Display,TEXT("SP_VERIFY COLD DONE"));}
        UI->RemoveFromParent();Still->UnregisterComponent();StillOwner->Destroy();
    }else{
    if(Cold){
        for(int L=0;L<Target->GetNumLODs();++L)SP_REQUIRE(!Target->IsMaterialSectionShown(Part,L),"second process restored OFF before F8");
        Step(false,true);Step(false,false);
        SP_REQUIRE(FVector2D(Border->GetRenderTransform().Translation).Equals(FVector2D(-35.,28.),0.01),"second process restored exact offset after F8");
        SP_REQUIRE(State->GetText().ToString()==TEXT("OFF"),"second process button reflects saved OFF");
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY COLD DONE"));
        Toggle->OnClicked.Broadcast();Step(false,false);Step(false,true);Step(false,false);
    }
    if(!Target->IsMaterialSectionShown(Part,0)){Step(true,false);Step(false,false);}
    auto* Pos=FindFProperty<FStructProperty>(PanelClass,TEXT("SPOffset"));
    *Pos->ContainerPtrToValuePtr<FVector2D>(UI)=FVector2D::ZeroVector;
    Step(false,true);
    SP_REQUIRE(Border->IsVisible() && PC->bShowMouseCursor,"F8 opens panel");
    Step(false,true);
    SP_REQUIRE(Border->IsVisible(),"F8 edge only");
    Step(false,false);
    SP_REQUIRE(Still->IsMaterialSectionShown(Part,0) && Still->GetMaterial(Part)==StillMat,"opening panel repairs non-ticking preview and follows its own material");
    auto* Stats=Cast<UTextBlock>(UI->GetWidgetFromName(TEXT("SPMetrics")));
    auto Count=[&](FName Key){auto* Prop=FindFProperty<FIntProperty>(PanelClass,Key);return Prop?Prop->GetPropertyValue_InContainer(UI):-1;};
    auto* Targets=FindFProperty<FArrayProperty>(PanelClass,TEXT("SPTargets"));
    SP_REQUIRE(Targets,"tracked target array exists");
    auto CacheSize=[&](){return FScriptArrayHelper(Targets,Targets->ContainerPtrToValuePtr<void>(UI)).Num();};
    SP_REQUIRE(Stats && !Stats->GetText().IsEmpty() && CacheSize()==2 && Count(TEXT("SPShown"))==2,"two tracked instances, active section count");
    UE_LOG(LogTemp,Display,TEXT("SP_VERIFY COUNTS %s"),*Stats->GetText().ToString());
    SP_REQUIRE(Stats->GetText().ToString().Contains(TEXT("LOD")),"predicted component LOD diagnostic");
    if(TestFive){Still->SetPredictedLODLevel(1);Step(false,false);
        SP_REQUIRE(Stats->GetText().ToString().Contains(Config.Mesh==Config.Peers[0]?TEXT("B1"):TEXT("S1")),"separate LOD1 preview readout");
        Still->ShowMaterialSection(Part,Part,false,1);Step(false,false);
        SP_REQUIRE(Still->IsMaterialSectionShown(Part,1) && Count(TEXT("SPFixed"))==1,"isolated LOD1 mask repair counter");}
    auto* Grip=Cast<UButton>(UI->GetWidgetFromName(TEXT("SPDragBar")));
    SP_REQUIRE(Grip && Grip->OnPressed.IsBound() && Grip->OnReleased.IsBound() && !UI->GetWidgetFromName(TEXT("CloakShortcutHint")),"draggable header, no persistent hint");
    auto* Moving=FindFProperty<FBoolProperty>(PanelClass,TEXT("bIsMovingPanel"));
    Grip->OnPressed.Broadcast();SP_REQUIRE(Moving && Moving->GetPropertyValue_InContainer(UI),"drag press");
    Step(false,false);
    auto* Prev=FindFProperty<FStructProperty>(PanelClass,TEXT("SPPrev"));
    SP_REQUIRE(Prev && Prev->Struct==TBaseStructure<FVector2D>::Get(),"drag vector");
    *Prev->ContainerPtrToValuePtr<FVector2D>(UI)-=FVector2D(-35.,28.);
    Step(false,false);
    SP_REQUIRE(Border->GetRenderTransform().Translation.Size()>1.f,"drag moves the rendered panel");
    Grip->OnReleased.Broadcast();SP_REQUIRE(!Moving->GetPropertyValue_InContainer(UI),"drag release");
    Step(false,false);
    const auto Dragged=FVector2D(Border->GetRenderTransform().Translation);
    auto* Saved=UGameplayStatics::LoadGameFromSlot(Config.SaveSlot(),0);
    SP_REQUIRE(Saved && Saved->GetClass()->GetName()==TEXT("BP_SPOptions_C") && !DiskError->GetPropertyValue_InContainer(UI),"real per-character save written after drag");
    auto* SavedPos=FindFProperty<FStructProperty>(Saved->GetClass(),TEXT("SavedOffset"));
    auto* SavedBit=FindFProperty<FBoolProperty>(Saved->GetClass(),First.SaveField);
    SP_REQUIRE(SavedPos && SavedBit && SavedPos->ContainerPtrToValuePtr<FVector2D>(Saved)->Equals(Dragged,0.01),"disk contains exact drag offset");
    TestWidget->SlatePrepass(1.f);
    auto* Drag=FindFProperty<FStructProperty>(PanelClass,TEXT("SPOffset"));
    SP_REQUIRE(Drag && Border->GetDesiredSize().Y>1,"panel has layout before viewport resize");
    *Drag->ContainerPtrToValuePtr<FVector2D>(UI)=FVector2D(-4000,3400);
    UI->Tick(FGeometry::MakeRoot(FVector2D(900,600),FSlateLayoutTransform()),1.f/60.f);
    auto Fitted=Border->GetRenderTransform().Translation;
    SP_REQUIRE(Fitted.X<0 && Fitted.X>=Border->GetDesiredSize().X+36-900-.01 && Fitted.Y<300 && Fitted.Y>0,"resize clamps panel within 900x600 local units");
    *Drag->ContainerPtrToValuePtr<FVector2D>(UI)=Dragged;
    Border->SetRenderTranslation(*Drag->ContainerPtrToValuePtr<FVector2D>(UI));Step(false,false);
    // Spawn a second independent presentation of the same mesh. A hidden custom
    // section and per-component material overrides simulate two possible preview changes.
    auto* PreviewOwner=W->SpawnActor<AActor>();
    auto* Preview=NewObject<USkeletalMeshComponent>(PreviewOwner);
    Preview->SetSkeletalMeshAsset(Mesh);Preview->SetAnimationMode(EAnimationMode::AnimationSingleNode);
    PreviewOwner->SetRootComponent(Preview);Preview->RegisterComponent();
    auto RefreshPreview=[&](){Preview->TickAnimation(1.f/60.f,false);Preview->RefreshBoneTransforms();};
    auto* PreviewAnim=Preview->GetPostProcessInstance();
    SP_REQUIRE(PreviewAnim && PreviewAnim!=Anim,"independent preview instance");
    auto* Parent=Config.Mirrors.FindByPredicate([&](const auto& Pair){return Pair.Key==Part;});
    SP_REQUIRE(Parent,"known source slot");
    auto* Override=Preview->CreateDynamicMaterialInstance(Parent->Value);
    SP_REQUIRE(Override,"preview received a dynamic material");
    for(int L=0;L<Preview->GetNumLODs();++L)Preview->ShowMaterialSection(Part,Part,false,L);
    RefreshPreview();RefreshPreview();
    SP_REQUIRE(ViewProp->GetObjectPropertyValue_InContainer(PreviewAnim)==UI && Overlay->GetChildren()->Num()==1,"preview reuses one panel without a key");
    SP_REQUIRE(Preview->GetMaterial(Part)==Override && Target->GetMaterial(Part)!=Override,"preview follows local material only");
    SP_REQUIRE(Preview->IsMaterialSectionShown(Part,0),"preview recovers hidden section at startup");
    for(const auto& C:Config.Controls){
        if(C.Palette()||C.Route!=Config.Local)continue;
        auto* B=Cast<UButton>(UI->GetWidgetFromName(C.Button));SP_REQUIRE(B && B->OnClicked.IsBound(),"control button bound");
        B->OnClicked.Broadcast();Step(false,false);RefreshPreview();
        for(int L=0;L<Still->GetNumLODs();++L)for(int K:C.Slots)SP_REQUIRE(!Still->IsMaterialSectionShown(K,L),"button controls non-ticking preview");
        const int LLast=Still->GetNumLODs()-1;
        Still->ShowMaterialSection(C.Slots[0],C.Slots[0],true,LLast);Step(false,false);
        SP_REQUIRE(!Still->IsMaterialSectionShown(C.Slots[0],LLast),"last LOD reset recovered independently");
        for(int L=0;L<Preview->GetNumLODs();++L)for(int K:C.Slots)SP_REQUIRE(!Preview->IsMaterialSectionShown(K,L),"preview button hides section");
        Preview->ShowMaterialSection(C.Slots[0],C.Slots[0],true,0);RefreshPreview();
        SP_REQUIRE(!Preview->IsMaterialSectionShown(C.Slots[0],0),"preview resists section reset");
        for(int L=0;L<Target->GetNumLODs();++L) for(int K=0;K<Mesh->GetMaterials().Num();K++){
            if(Target->IsMaterialSectionShown(K,L)==C.Slots.Contains(K))return 7;
        }
        KeyInput(C.Key,true);UI->Tick(FGeometry(),1.f/60.f);
        KeyInput(C.Key,false);UI->Tick(FGeometry(),1.f/60.f);
        RefreshPreview();
        for(int L=0;L<Still->GetNumLODs();++L)for(int K:C.Slots)SP_REQUIRE(Still->IsMaterialSectionShown(K,L),"hotkey restores non-ticking preview");
        for(int L=0;L<Preview->GetNumLODs();++L)for(int K:C.Slots)SP_REQUIRE(Preview->IsMaterialSectionShown(K,L),"preview hotkey restores section");
        for(int L=0;L<Target->GetNumLODs();++L)for(int K:C.Slots)SP_REQUIRE(Target->IsMaterialSectionShown(K,L),"per-control restore");
    }
    // A renamed asset retaining every original and added slot should work. A lookalike
    // with the wrong base layout must not qualify even if its new slot has the same name.
    if(TestFive){
        auto* Clone=DuplicateObject<USkeletalMesh>(Mesh,GetTransientPackage());
        FAssetCompilingManager::Get().FinishAllCompilation();
        auto* Dummy=W->SpawnActor<APawn>();auto* Copy=NewObject<USkeletalMeshComponent>(Dummy);
        Copy->SetDisablePostProcessBlueprint(true);Copy->SetSkeletalMeshAsset(Clone);Dummy->SetRootComponent(Copy);Copy->RegisterComponent();
        Copy->SetComponentTickEnabled(false);Copy->SetLastRenderTime(W->GetTimeSeconds());
        Toggle->OnClicked.Broadcast();Step(false,false);
        SP_REQUIRE(Count(TEXT("SPCopies"))==1 && !Copy->IsMaterialSectionShown(Part,0),"exact renamed preview duplicate receives OFF");
        Clone->GetMaterials()[0].MaterialSlotName=TEXT("Unrelated_Test_Slot");
        Toggle->OnClicked.Broadcast();Step(false,false);
        SP_REQUIRE(Count(TEXT("SPCopies"))==0 && !Copy->IsMaterialSectionShown(Part,0),"lookalike with incompatible original slot excluded");
        Copy->UnregisterComponent();Dummy->Destroy();
    }
    Preview->UnregisterComponent();PreviewOwner->Destroy();
    Still->UnregisterComponent();StillOwner->Destroy();
    Toggle->OnClicked.Broadcast();
    Step(false,false);
    SP_REQUIRE(!Target->IsMaterialSectionShown(Part,0) && State->GetText().ToString()==TEXT("OFF"),"button hides cloak");
    for(int l=0;l<Target->GetNumLODs();++l){
        SP_REQUIRE(!Target->IsMaterialSectionShown(Part,l),"cloak hidden on test LOD");
        for(int32 i=0;i<Part;++i)if(!Target->IsMaterialSectionShown(i,l))return 3;
    }
    Step(false,false);
    SP_REQUIRE(!Target->IsMaterialSectionShown(Part,0),"no repeated click");
    auto* ReadOff=UGameplayStatics::LoadGameFromSlot(Config.SaveSlot(),0);
    SP_REQUIRE(ReadOff && SavedBit->GetPropertyValue_InContainer(ReadOff),"button saved OFF");
    Close->OnClicked.Broadcast();
    Step(false,false);
    SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor,"close restores cursor");
    SP_REQUIRE(CacheSize()==0,"closed panel releases preview references");
    Step(true,false);
    SP_REQUIRE(Target->IsMaterialSectionShown(Part,0) && State->GetText().ToString()==TEXT("ON"),"F7 shows while closed");
    Step(true,false);
    SP_REQUIRE(Target->IsMaterialSectionShown(Part,0),"F7 edge only");
    auto* ReadOn=UGameplayStatics::LoadGameFromSlot(Config.SaveSlot(),0);
    SP_REQUIRE(ReadOn && !SavedBit->GetPropertyValue_InContainer(ReadOn),"F7 saved ON with collapsed panel");
    for(int l=0;l<Target->GetNumLODs();++l)SP_REQUIRE(Target->IsMaterialSectionShown(Part,l),"cloak restored on test LOD");
    Step(false,false);
    PC->bShowMouseCursor=true;
    Step(false,true);Step(false,false);Step(false,true);
    SP_REQUIRE(!Border->IsVisible() && PC->bShowMouseCursor,"F8 preserves prior cursor");
    Step(false,false);
    PC->bShowMouseCursor=false;
    Step(false,true);Step(false,false);
    SP_REQUIRE(Border->GetRenderTransform().Translation.Size()>1.,"reopen keeps dragged position");
    // The follower check also loads both actual imported meshes together. Swap the target
    // while keeping the widget open. No animation tick is available on the replacement.
    auto* OtherMesh=Mesh;
    if(Config.ReuseHost){
        auto& Asset=Config.Peers[0];
        OtherMesh=LoadObject<USkeletalMesh>(nullptr,*(Asset+TEXT(".")+FPackageName::GetShortName(Asset)));
        SP_REQUIRE(OtherMesh && OtherMesh!=Mesh && OtherMesh->GetPostProcessAnimBlueprint().Get()==Host,"both actual assets reference the same animation host");
    }
    auto* OtherOwner=W->SpawnActor<ASkeletalMeshActor>();
    auto* Other=OtherOwner->GetSkeletalMeshComponent();Other->SetDisablePostProcessBlueprint(true);
    Other->SetSkeletalMeshAsset(OtherMesh);Other->SetComponentTickEnabled(false);
    Other->ShowMaterialSection(Part,Part,false,0);Other->SetLastRenderTime(W->GetTimeSeconds());
    for(int T=0;T<50;++T)UI->Tick(FGeometry(),1.f/60.f);
    UE_LOG(LogTemp,Display,TEXT("SP_VERIFY LATE %s"),*Stats->GetText().ToString());
    SP_REQUIRE(CacheSize()==2 && Other->IsMaterialSectionShown(Part,0),"late skeletal actor discovered without input");
    if(Config.ReuseHost)SP_REQUIRE(Count(TEXT("SPBody"))==1 && Count(TEXT("SPAlt"))==1,"base and variant counted separately");
    Target->SetVisibility(false);Step(false,false);
    SP_REQUIRE(Border->IsVisible() && TargetProp->GetObjectPropertyValue_InContainer(UI)==Other && CacheSize()==1,"handoff to visible preview when original leaves");
    Toggle->OnClicked.Broadcast();Step(false,false);
    SP_REQUIRE(!Other->IsMaterialSectionShown(Part,0) && Count(TEXT("SPShown"))==0,"non-ticking replacement responds to button");
    Step(true,false);Step(false,false);
    SP_REQUIRE(Other->IsMaterialSectionShown(Part,0) && Count(TEXT("SPShown"))==1,"non-ticking replacement responds to hotkey");
    Other->SetHiddenInGame(true);Step(false,false);
    SP_REQUIRE(CacheSize()==0,"last hidden component releases cache");
    OtherOwner->Destroy();
    SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor && !TargetProp->GetObjectPropertyValue_InContainer(UI),"cleanup when component hidden");
    SP_REQUIRE(UI->IsInViewport() && Overlay->GetChildren()->Num()==1,"temporary gap keeps a single collapsed controller");
    for(int Frame=0;Frame<210 && UI->IsInViewport();++Frame)TickPanel();
    SP_REQUIRE(!UI->IsInViewport() && Overlay->GetChildren()->Num()==0,"empty scene releases controller after bounded retries");
    {
        KeyInput(Config.PanelKey,true);Update();KeyInput(Config.PanelKey,false);
        SP_REQUIRE(Overlay->GetChildren()->Num()==0,"no panel with absent character");
        Target->SetVisibility(true);Update();
        KeyInput(First.Key,true);Update();
        auto* Second=View();
        SP_REQUIRE(Second && Second!=UI && Second->IsInViewport(),"F7 can reattach after visibility change");
        Second->Tick(FGeometry(),1.f/60.f);
        SP_REQUIRE(!Target->IsMaterialSectionShown(Part,0),"F7 first frame hides cloak");
        KeyInput(First.Key,false);Update();Second->Tick(FGeometry(),1.f/60.f);
        Second->RemoveFromParent();
        // A retained, visible-flag component is not sufficient to authorize the panel.
        Target->SetLastRenderTime(-100.f);
        for(int Frame=0;Frame<18 && (!View() || View()==Second);++Frame)Update();
        auto* Inactive=View();SP_REQUIRE(Inactive && Inactive!=Second,"silent bootstrap without a recent render or key");
        Target->ShowMaterialSection(Part,Part,true,0);
        Inactive->Tick(FGeometry(),1.f/60.f);
        auto* InactiveBorder=CastChecked<UBorder>(Inactive->GetWidgetFromName(TEXT("CloakPanel")));
        SP_REQUIRE(!Target->IsMaterialSectionShown(Part,0) && Inactive->IsInViewport() && !InactiveBorder->IsVisible() && !PC->bShowMouseCursor,"stale preview restores OFF before F8");
        KeyInput(Config.PanelKey,true);Inactive->Tick(FGeometry(),1.f/60.f);KeyInput(Config.PanelKey,false);Update();
        SP_REQUIRE(!InactiveBorder->IsVisible() && !PC->bShowMouseCursor,"stale visible copy alone cannot show panel");
        auto* StageActor=W->SpawnActor<AActor>();auto* Stage=NewObject<USkeletalMeshComponent>(StageActor);
        Stage->SetDisablePostProcessBlueprint(true);Stage->SetSkeletalMeshAsset(Mesh);StageActor->SetRootComponent(Stage);
        Stage->RegisterComponent();Stage->SetComponentTickEnabled(false);Stage->SetLastRenderTime(W->GetTimeSeconds());
        for(int i=0;i<430;++i)W->SpawnActor<AActor>();
        for(int Frame=0;Frame<32 && TargetProp->GetObjectPropertyValue_InContainer(Inactive)!=Stage;++Frame)Inactive->Tick(FGeometry(),1.f/60.f);
        SP_REQUIRE(TargetProp->GetObjectPropertyValue_InContainer(Inactive)==Stage && !Stage->IsMaterialSectionShown(Part,0) && !InactiveBorder->IsVisible() && !PC->bShowMouseCursor,"ordinary late preview restores without input after a gap");
        KeyInput(Config.PanelKey,true);Update();auto* StageUI=View();
        SP_REQUIRE(StageUI==Inactive,"reuse collapsed controller after handoff");
        StageUI->Tick(FGeometry(),1.f/60.f);KeyInput(Config.PanelKey,false);Update();
        for(int i=0;i<4 && StageUI->IsInViewport();++i)StageUI->Tick(FGeometry(),1.f/60.f);
        auto* StageBorder=Cast<UBorder>(StageUI->GetWidgetFromName(TEXT("CloakPanel")));
        SP_REQUIRE(StageUI->IsInViewport() && StageBorder && StageBorder->IsVisible() && TargetProp->GetObjectPropertyValue_InContainer(StageUI)==Stage,"ordinary actor with disabled animation found after foreground search");
        SP_REQUIRE(!Stage->IsMaterialSectionShown(Part,0) && FVector2D(StageBorder->GetRenderTransform().Translation).Equals(Dragged,0.01),"fresh widget restores OFF and position on ordinary preview");
        auto IsEmpty=[&](FName Name){auto* Arr=FindFProperty<FArrayProperty>(PanelClass,Name);return FScriptArrayHelper(Arr,Arr->ContainerPtrToValuePtr<void>(StageUI)).Num()==0;};
        SP_REQUIRE(IsEmpty(TEXT("SPStageActors")) && IsEmpty(TEXT("SPComponents")) && IsEmpty(TEXT("SPAttachments")),"bounded actor search releases scratch arrays");
        KeyInput(First.Key,true);StageUI->Tick(FGeometry(),1.f/60.f);KeyInput(First.Key,false);
        SP_REQUIRE(Stage->IsMaterialSectionShown(Part,0),"ordinary preview actor responds to F7");
        StageUI->Tick(FGeometry(),1.f/60.f);
        CastChecked<UButton>(StageUI->GetWidgetFromName(First.Button))->OnClicked.Broadcast();StageUI->Tick(FGeometry(),1.f/60.f);
        SP_REQUIRE(!Stage->IsMaterialSectionShown(Part,0),"ordinary preview button saves OFF again");
        auto* NewOwner=W->SpawnActor<AActor>();auto* NewBody=NewObject<USkeletalMeshComponent>(NewOwner);
        NewBody->SetDisablePostProcessBlueprint(true);NewBody->SetSkeletalMeshAsset(Mesh);NewOwner->SetRootComponent(NewBody);
        NewBody->RegisterComponent();NewBody->SetComponentTickEnabled(false);NewBody->SetLastRenderTime(W->GetTimeSeconds());
        for(int i=0;i<432;++i)W->SpawnActor<AActor>();
        StageActor->SetActorHiddenInGame(true);
        StageUI->Tick(FGeometry(),1.f/60.f);
        SP_REQUIRE(!StageBorder->IsVisible() && !PC->bShowMouseCursor && StageUI->IsInViewport(),"pending handoff hides panel and restores cursor");
        for(int i=0;i<5 && StageUI->IsInViewport();++i)StageUI->Tick(FGeometry(),1.f/60.f);
        // Losing the owner while the search is pending consumes the old F8 input.
        SP_REQUIRE(StageUI->IsInViewport() && !StageBorder->IsVisible() && !PC->bShowMouseCursor &&
            TargetProp->GetObjectPropertyValue_InContainer(StageUI)==NewBody && !NewBody->IsMaterialSectionShown(Part,0),
            "handoff after a gap preserves OFF and requires fresh F8");
        KeyInput(Config.PanelKey,true);StageUI->Tick(FGeometry(),1.f/60.f);
        KeyInput(Config.PanelKey,false);StageUI->Tick(FGeometry(),1.f/60.f);
        SP_REQUIRE(StageBorder->IsVisible() && PC->bShowMouseCursor && !NewBody->IsMaterialSectionShown(Part,0),
            "fresh F8 opens on new ordinary preview with OFF state preserved");
        NewOwner->SetActorHiddenInGame(true);Target->SetVisibility(false);
        for(int i=0;i<220 && StageUI->IsInViewport();++i)StageUI->Tick(FGeometry(),1.f/60.f);
        NewOwner->Destroy();

        SP_REQUIRE(!StageUI->IsInViewport() && !PC->bShowMouseCursor && IsEmpty(TEXT("SPTargets")),"owner hidden drops panel and cursor even with recent render");
        StageActor->Destroy();
    }
    }
    return Finish();
}





